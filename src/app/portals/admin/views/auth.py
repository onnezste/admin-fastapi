"""登录 / 登出 SSR 视图。

表单字段：username, password, next（可选跳转目标）。
登录成功走 302，失败回渲登录页并显示 error。
"""

from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.deps import ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME
from app.api.rate_limit import rate_limit_login
from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    jwt_revoke,
)
from app.portals.admin.deps import resolve_admin_user
from app.portals.admin.templates import templates
from app.services import audit as audit_service
from app.services import system_notify
from app.services.auth import (
    AccountInactiveError,
    AccountLockedError,
    InvalidCredentialsError,
    authenticate,
)

router = APIRouter()


def _safe_next(raw: str | None) -> str:
    """拒绝外部域，只允许站内相对路径作为跳转目标。"""
    if raw and raw.startswith("/") and not raw.startswith("//"):
        return raw
    return "/admin"


@router.get("/login", name="admin.login_page")
async def login_page(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    next: str = "/admin",
) -> Response:
    """渲染登录页。
    只有用完整链条（token 有效 + 未吊销 + 用户存在且启用）都通过才跳 next；
    cookie 存在但任一环节失败 → 清 cookie 再渲染登录页，避免与 `/admin/` 互跳死循环。
    """
    raw = request.cookies.get(ACCESS_COOKIE_NAME)
    if raw is not None:
        user = await resolve_admin_user(session, raw)
        if user is not None:
            return RedirectResponse(_safe_next(next), status_code=302)
        # cookie 存在但无法换得有效用户：清掉
        response = templates.TemplateResponse(
            request,
            "admin/login.html",
            {"error": None, "next": _safe_next(next)},
        )
        response.delete_cookie(ACCESS_COOKIE_NAME, path="/")
        response.delete_cookie(REFRESH_COOKIE_NAME, path="/api/v1/auth")
        return response
    return templates.TemplateResponse(
        request,
        "admin/login.html",
        {"error": None, "next": _safe_next(next)},
    )


@router.post(
    "/login",
    name="admin.login_submit",
    dependencies=[Depends(rate_limit_login)],
)
async def login_submit(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    username: Annotated[str, Form(min_length=3, max_length=32)],
    password: Annotated[str, Form(min_length=1, max_length=200)],
    next: Annotated[str, Form()] = "/admin",
) -> Response:
    """表单 POST 登录：限流 + 审计 + 校验 → 下发 cookie → 302 到 next。"""
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    try:
        user = await authenticate(
            session,
            username,
            password,
            client_ip=client_ip,
        )
    except (InvalidCredentialsError, AccountInactiveError, AccountLockedError) as exc:
        await audit_service.log_independent(
            "login.failure",
            actor_username=username,
            ip=client_ip,
            user_agent=user_agent,
            detail=str(exc),
        )
        # 系统告警（TG/WA/Webhook）：登录失败
        await system_notify.notify_event(
            "admin.login.failure",
            f"管理员登录失败：{username}",
            extra={"ip": client_ip or "-", "reason": str(exc), "user_agent": user_agent or "-"},
        )
        return templates.TemplateResponse(
            request,
            "admin/login.html",
            {"error": str(exc), "next": _safe_next(next)},
            status_code=401,
        )

    assert user.id is not None
    await audit_service.log(
        session,
        "login.success",
        actor_user_id=user.id,
        actor_username=user.username,
        ip=client_ip,
        user_agent=user_agent,
    )
    await session.commit()
    # 系统告警：管理员登录成功
    await system_notify.notify_event(
        "admin.login.success",
        f"管理员登录成功：{user.username}",
        extra={"user_id": user.id, "ip": client_ip or "-"},
    )

    target = _safe_next(next)
    response = RedirectResponse(target, status_code=302)

    settings = get_settings()
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=create_access_token(user.id),
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=create_refresh_token(user.id),
        max_age=settings.refresh_token_expire_days * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/api/v1/auth",
    )
    return response


async def _revoke_admin_cookies(request: Request) -> None:
    """把 admin cookie 里的两个 token 加入黑名单；解码失败静默跳过。"""
    for name in (ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME):
        raw = request.cookies.get(name)
        if not raw:
            continue
        try:
            payload = decode_token(raw)
        except jwt.PyJWTError:
            continue
        await jwt_revoke(payload.jti, payload.exp)


@router.post("/logout", name="admin.logout")
async def logout(request: Request) -> Response:
    """清 cookie、吊销 token、跳回登录页。"""
    await _revoke_admin_cookies(request)
    response = RedirectResponse("/admin/login", status_code=302)
    response.delete_cookie(ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(REFRESH_COOKIE_NAME, path="/api/v1/auth")
    return response
