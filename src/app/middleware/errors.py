"""全局异常处理：403 / 404 / 500 的 SSR 友好渲染。

分发规则（按 request.url.path）：
- `/api/*` → 沿用 FastAPI 默认 JSON 响应（`{"detail": ...}`）
- `/admin/*` → 渲染 `templates/admin/_error.html`（带完整 admin 布局）
- 其他（C 端门户）→ 渲染 `templates/client/_error.html`（带 nav + i18n）

如此同一个"权限不足"/"页面不存在"对 API 客户端、管理员、访客三方都得体。
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exceptions import HTTPException as FastAPIHTTPException
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, Response

# 这些前缀走 JSON 响应，不渲染 HTML
_JSON_PREFIXES: tuple[str, ...] = (
    "/api/",
    "/metrics",
    "/health",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/static/",
)


def _is_json_path(request: Request) -> bool:
    path = request.url.path
    return any(path.startswith(p) for p in _JSON_PREFIXES)


def _is_admin_path(request: Request) -> bool:
    return request.url.path.startswith("/admin")


def _error_context(status_code: int, detail: str) -> dict[str, Any]:
    """两个 portal 共用的错误上下文。"""
    title_map = {403: "无权访问", 404: "页面不存在", 500: "服务出错"}
    return {
        "status_code": status_code,
        "title": title_map.get(status_code, "出错了"),
        "detail": detail,
    }


async def http_exception_handler(request: Request, exc: Exception) -> Response:
    """FastAPI / Starlette HTTPException 统一出口。

    只改 403 / 404 / 500 的展现；其他状态码仍按默认 JSON 返回，避免误伤。
    """
    # 兼容两套 HTTPException
    status_code = getattr(exc, "status_code", 500)
    detail = getattr(exc, "detail", "服务出错")
    headers: dict[str, str] | None = getattr(exc, "headers", None)

    # API / 静态资源 / 探针 路径：恢复默认 JSON 行为
    if _is_json_path(request):
        return JSONResponse(
            {"detail": detail},
            status_code=status_code,
            headers=headers,
        )

    # 只接管 403 / 404；其他 HTTPException（例如 401 登录跳转、400 业务错）
    # 走默认 JSON 让上层处理
    if status_code not in (403, 404):
        return JSONResponse(
            {"detail": detail},
            status_code=status_code,
            headers=headers,
        )

    # SSR 渲染：按路径选模板
    ctx = _error_context(status_code, str(detail))
    if _is_admin_path(request):
        from app.portals.admin.templates import templates as admin_templates  # noqa: PLC0415

        return admin_templates.TemplateResponse(
            request,
            "admin/_error.html",
            ctx,
            status_code=status_code,
            headers=headers,
        )
    from app.portals.client.templates import templates as client_templates  # noqa: PLC0415

    return client_templates.TemplateResponse(
        request,
        "client/_error.html",
        ctx,
        status_code=status_code,
        headers=headers,
    )


def register_error_handlers(app: Any) -> None:
    """挂到 FastAPI app 上；覆盖 HTTPException 两种来源 + 404 fallback。"""
    app.add_exception_handler(FastAPIHTTPException, http_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
