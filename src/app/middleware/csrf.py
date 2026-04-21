"""CSRF 防护：double-submit cookie 模式（纯 ASGI middleware）。

策略（轻量 + 无状态）：
- 首次访问 SSR 页面时，响应里下发 `csrftoken` Cookie（明文随机串，非 HttpOnly，
  页面能读；SameSite=Lax 能挡绝大多数跨站 POST）；
- 所有 unsafe 方法（POST/PUT/PATCH/DELETE）都要求请求里带 CSRF token：
  - 表单：隐藏字段 `csrf_token=...`，与 Cookie 比对；
  - HTMX / Ajax：请求头 `X-CSRF-Token: ...`，与 Cookie 比对。
- JSON API（/api/v1/*）**豁免**：这些接口用 JWT Cookie；SameSite=Lax 足够防 CSRF。
- 限流接口（/login 等）也要保护；但 GET 免查。

为什么纯 ASGI 不用 BaseHTTPMiddleware：
- BaseHTTPMiddleware 会把 request 重新包一层给下游；中间件里 `await request.form()`
  已经把 body 流读完，但下游拿到的是另一个 Request，body 流空了 → FastAPI 解析
  form 得 null → 返 422。
- 纯 ASGI：自己读 body 字节 → 抽 csrf → 构造新的 `receive` 把字节重新塞给下游。
"""

from __future__ import annotations

import secrets
from typing import Any
from urllib.parse import parse_qsl

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings

CSRF_COOKIE_NAME = "csrftoken"
CSRF_HEADER_NAME = "x-csrf-token"
CSRF_FORM_FIELD = "csrf_token"
_TOKEN_BYTES = 32  # urlsafe 编码后 ~43 字符

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_EXEMPT_PREFIXES: tuple[str, ...] = (
    "/api/",
    "/metrics",
    "/health",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/static/",
)
_MAX_FORM_BODY_BYTES = 4 * 1024 * 1024  # 4 MB
_FORM_CONTENT_PREFIXES = ("application/x-www-form-urlencoded", "multipart/form-data")


def _generate_token() -> str:
    return secrets.token_urlsafe(_TOKEN_BYTES)


def get_csrf_token(request: Request) -> str:
    """给 Jinja 模板调用：取当前 request 的 CSRF token。

    优先读 Cookie；否则读 middleware 塞进 request.state 的值；再没有返回空串。
    """
    cookie = request.cookies.get(CSRF_COOKIE_NAME)
    if cookie:
        return cookie
    return getattr(request.state, "csrf_token", "")


def _cookies_from_scope(scope: Scope) -> dict[str, str]:
    """从 ASGI scope 解析 Cookie 头，避免构造完整 Request。"""
    raw = Headers(scope=scope).get("cookie", "")
    out: dict[str, str] = {}
    if not raw:
        return out
    for part in raw.split(";"):
        piece = part.strip()
        if "=" not in piece:
            continue
        k, v = piece.split("=", 1)
        out[k.strip()] = v.strip()
    return out


async def _read_body_once(receive: Receive) -> tuple[bytes, bool]:
    """把 body 一次性读进内存，返回 (body, too_large)。"""
    chunks: list[bytes] = []
    total = 0
    more = True
    while more:
        msg = await receive()
        if msg["type"] != "http.request":
            break
        body = msg.get("body", b"") or b""
        chunks.append(body)
        total += len(body)
        if total > _MAX_FORM_BODY_BYTES:
            return (b"".join(chunks), True)
        more = bool(msg.get("more_body", False))
    return (b"".join(chunks), False)


def _extract_form_token(body: bytes, content_type: str) -> str | None:
    """从 urlencoded body 里抽 csrf_token。multipart 走 header。"""
    if content_type.startswith("application/x-www-form-urlencoded"):
        try:
            pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True)
        except UnicodeDecodeError:
            return None
        for k, v in pairs:
            if k == CSRF_FORM_FIELD:
                return v
    return None


def _make_replay_receive(body: bytes) -> Receive:
    """一次性把 body 字节交给下游，然后标 disconnect。"""
    sent = False

    async def receive() -> Message:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return receive


def _is_exempt(path: str) -> bool:
    return any(path.startswith(p) for p in _EXEMPT_PREFIXES)


class CSRFMiddleware:
    """double-submit cookie CSRF；纯 ASGI 实现，body 读一次 replay 给下游。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET")

        if _is_exempt(path):
            await self.app(scope, receive, send)
            return

        cookies = _cookies_from_scope(scope)
        cookie_token = cookies.get(CSRF_COOKIE_NAME)

        # --- unsafe 方法：校验 token ---
        if method not in _SAFE_METHODS:
            content_type = Headers(scope=scope).get("content-type", "").lower()
            header_token = Headers(scope=scope).get(CSRF_HEADER_NAME)

            body: bytes = b""
            downstream_receive: Receive = receive
            if content_type.startswith(_FORM_CONTENT_PREFIXES):
                body, too_large = await _read_body_once(receive)
                if too_large:
                    await self._reject(scope, send, status_code=413, detail="请求体过大")
                    return
                downstream_receive = _make_replay_receive(body)

            submitted = header_token
            if not submitted and content_type.startswith(_FORM_CONTENT_PREFIXES):
                submitted = _extract_form_token(body, content_type)

            if (
                not cookie_token
                or not submitted
                or not secrets.compare_digest(cookie_token, submitted)
            ):
                await self._reject(scope, send, status_code=403, detail="CSRF token 缺失或无效")
                return

            self._set_state(scope, cookie_token)
            await self.app(scope, downstream_receive, send)
            return

        # --- safe 方法：不校验；必要时下发 cookie ---
        new_token = cookie_token or _generate_token()
        self._set_state(scope, new_token)

        if cookie_token:
            await self.app(scope, receive, send)
            return

        await self.app(scope, receive, self._wrap_send(send, new_token))

    @staticmethod
    def _set_state(scope: Scope, token: str) -> None:
        state: dict[str, Any] = scope.setdefault("state", {})
        state["csrf_token"] = token

    async def _reject(self, scope: Scope, send: Send, *, status_code: int, detail: str) -> None:
        response = JSONResponse({"detail": detail}, status_code=status_code)
        await response(scope, self._empty_receive, send)

    @staticmethod
    async def _empty_receive() -> Message:
        return {"type": "http.disconnect"}

    def _wrap_send(self, send: Send, token: str) -> Send:
        """首次响应时追加 Set-Cookie 头；仅在 http.response.start 插入一次。"""
        settings = get_settings()
        secure_flag = "Secure; " if settings.is_production else ""
        cookie_value = (
            f"{CSRF_COOKIE_NAME}={token}; Path=/; Max-Age={60 * 60 * 24}; "
            f"SameSite=Lax; {secure_flag}"
        ).strip()

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(raw=list(message.get("headers", [])))
                headers.append("set-cookie", cookie_value)
                message = {**message, "headers": headers.raw}
            await send(message)

        return wrapped
