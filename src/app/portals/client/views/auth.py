"""C 端会员登录 / 注册 / 登出。

设计要点：
- 登录 / 注册表单 POST 直接 302 + 下发 Cookie（SSR 习惯）；
- Cookie 命名 `member_access_token` / `member_refresh_token`，不与后台冲突；
- 限流复用后台那套（每 IP 60s ≤ 10 次），防暴破。
"""

from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.rate_limit import rate_limit, rate_limit_login
from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    jwt_revoke,
)
from app.models.member import MemberSource
from app.portals.client.deps import (
    MEMBER_ACCESS_COOKIE_NAME,
    MEMBER_REFRESH_COOKIE_NAME,
    MEMBER_TOKEN_SCOPE,
    _load_member_from_token,
)
from app.portals.client.templates import templates
from app.schemas.member_auth import MemberRegisterRequest
from app.services import member_auth as auth_service
from app.services import system_notify, verification_code
from app.services.email_templates import render_email
from app.services.member import (
    MemberEmailTakenError,
    MemberMobileTakenError,
    MemberUsernameTakenError,
)
from app.services.member_auth import (
    MemberAccountInactiveError,
    MemberAccountLockedError,
    MemberInvalidCredentialsError,
)
from app.services.notifications.base import NotificationPayload
from app.services.verification_code import InvalidCodeError, SendCooldownError
from app.tasks.notify import send_notification

router = APIRouter()


def _safe_next(raw: str | None) -> str:
    """只允许站内路径；其他一律回首页。"""
    if raw and raw.startswith("/") and not raw.startswith("//"):
        return raw
    return "/"


def _set_member_cookies(response: Response, member_id: int) -> None:
    """下发会员 token cookies；token 内嵌 scope=member 以防与后台 token 混用。"""
    settings = get_settings()
    extra = {"scope": MEMBER_TOKEN_SCOPE}
    response.set_cookie(
        key=MEMBER_ACCESS_COOKIE_NAME,
        value=create_access_token(member_id, extra_claims=extra),
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )
    response.set_cookie(
        key=MEMBER_REFRESH_COOKIE_NAME,
        value=create_refresh_token(member_id),
        max_age=settings.refresh_token_expire_days * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/api/v1/member-auth",
    )


# ---------- 登录 ----------


@router.get("/login", name="client.login_page")
async def login_page(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    next: str = "/",
) -> Response:
    """渲染登录页。已登录（token 有效）直接跳 next；
    无效 token 清 cookie 再渲染，避免 302 死循环（密钥轮换 / 过期后常见）。
    """
    from app.services.feature_flag import is_enabled  # noqa: PLC0415

    raw = request.cookies.get(MEMBER_ACCESS_COOKIE_NAME)
    stale_cookie = False
    if raw:
        member = await _load_member_from_token(raw, session)
        if member is not None:
            return RedirectResponse(_safe_next(next), status_code=302)
        stale_cookie = True

    oauth_providers = [
        p for p in ("github", "wechat") if await is_enabled(session, f"auth.oauth_{p}")
    ]
    response = templates.TemplateResponse(
        request,
        "client/login.html",
        {
            "current_member": None,
            "error": None,
            "next": _safe_next(next),
            "oauth_providers": oauth_providers,
        },
    )
    if stale_cookie:
        response.delete_cookie(MEMBER_ACCESS_COOKIE_NAME, path="/")
        response.delete_cookie(MEMBER_REFRESH_COOKIE_NAME, path="/api/v1/member-auth")
    return response


@router.post(
    "/login",
    name="client.login_submit",
    dependencies=[Depends(rate_limit_login)],
)
async def login_submit(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    login: Annotated[str, Form(min_length=1, max_length=128)],
    password: Annotated[str, Form(min_length=1, max_length=200)],
    next: Annotated[str, Form()] = "/",
) -> Response:
    client_ip = request.client.host if request.client else None
    try:
        member = await auth_service.authenticate_member(
            session, login, password, client_ip=client_ip
        )
    except (
        MemberInvalidCredentialsError,
        MemberAccountInactiveError,
        MemberAccountLockedError,
    ) as exc:
        return templates.TemplateResponse(
            request,
            "client/login.html",
            {
                "current_member": None,
                "error": str(exc),
                "next": _safe_next(next),
                "login_value": login,
            },
            status_code=401,
        )
    await session.commit()

    assert member.id is not None
    await system_notify.notify_event(
        "member.login.success",
        f"会员登录：{member.username or member.mobile or member.email}",
        extra={"member_id": member.id, "ip": client_ip or "-"},
    )
    response = RedirectResponse(_safe_next(next), status_code=302)
    _set_member_cookies(response, member.id)
    return response


# ---------- 注册 ----------


@router.get("/register", name="client.register_page")
async def register_page(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    next: str = "/",
) -> Response:
    raw = request.cookies.get(MEMBER_ACCESS_COOKIE_NAME)
    if raw:
        member = await _load_member_from_token(raw, session)
        if member is not None:
            return RedirectResponse(_safe_next(next), status_code=302)
        # 无效 cookie 继续渲染注册页
    return templates.TemplateResponse(
        request,
        "client/register.html",
        {"current_member": None, "error": None, "next": _safe_next(next), "form": {}},
    )


_VERIFY_PURPOSE_REGISTER = "register"
_REGISTER_EMAIL_CHANNEL = "primary_email_resend"


@router.post(
    "/register/send-code",
    name="client.register.send_code",
    dependencies=[
        Depends(rate_limit_login),
        Depends(rate_limit("reg_send_code_ip", limit=10, window_sec=3600)),
    ],
)
async def register_send_code(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    email: Annotated[str, Form(max_length=128)],
) -> dict[str, str]:
    """邮箱注册第一步：向邮箱发送 6 位验证码。

    策略：
    - 同邮箱两次发送最短间隔 60s（verification_code 内部限流）；
    - IP 限流 10/小时；登录限流 10/60s 共享（防喷垃圾）；
    - 若邮箱已被注册，仍返回相同文案不泄露存在性。
    """
    addr = (email or "").strip().lower()
    if "@" not in addr or len(addr) < 5:
        return {"detail": "请填写合法邮箱"}

    # 已注册邮箱：走同款文案，不发码，不泄露存在性
    from app.repositories import member as member_repo  # noqa: PLC0415

    if await member_repo.email_exists(session, addr):
        return {"detail": "验证码已发送，请查收邮箱"}

    # 预检：通道 enabled + config 非空，避免"假成功"——code 已生成但邮件永远发不出去。
    from app.services.notifications.dispatcher import _load_channel  # noqa: PLC0415

    channel = await _load_channel(session, _REGISTER_EMAIL_CHANNEL)
    if channel is None or not channel.get("enabled"):
        return {"detail": "邮件服务未启用，请联系管理员（后台→通知通道→启用 primary_email_resend）"}
    cfg = channel.get("config") or {}
    if not cfg.get("api_key") or not cfg.get("from_addr"):
        return {"detail": "邮件服务配置不完整（缺 api_key 或 from_addr），请联系管理员"}

    try:
        code = await verification_code.issue_code(_VERIFY_PURPOSE_REGISTER, addr)
    except SendCooldownError as exc:
        return {"detail": str(exc), "retry_after": str(exc.retry_after)}

    settings = get_settings()
    subject, html, text = render_email(
        "verification_code_register",
        site_name=settings.app_name,
        code=code,
        valid_minutes=10,
    )
    payload = NotificationPayload(
        subject=subject,
        body_html=html,
        body_text=text,
        to=addr,
    )
    # 走 Resend 通道投递（通道预检已通过）
    await send_notification.kiq(
        channel_code=_REGISTER_EMAIL_CHANNEL,
        payload_dict=payload.to_dict(),
    )
    return {"detail": "验证码已发送，请查收邮箱（10 分钟内有效）"}


@router.post(
    "/register",
    name="client.register_submit",
    dependencies=[Depends(rate_limit_login)],
)
async def register_submit(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    email: Annotated[str, Form(max_length=128)],
    code: Annotated[str, Form(min_length=6, max_length=6)],
    password: Annotated[str, Form(min_length=8, max_length=200)],
    confirm_password: Annotated[str, Form(min_length=8, max_length=200)],
    username: Annotated[str, Form(max_length=32)] = "",
    mobile: Annotated[str, Form(max_length=20)] = "",
    nickname: Annotated[str, Form(max_length=64)] = "",
    next: Annotated[str, Form()] = "/",
) -> Response:
    form_data = {
        "username": username,
        "mobile": mobile,
        "email": email,
        "nickname": nickname,
    }
    addr = (email or "").strip().lower()

    if password != confirm_password:
        return templates.TemplateResponse(
            request,
            "client/register.html",
            {
                "current_member": None,
                "error": "两次密码不一致",
                "next": _safe_next(next),
                "form": form_data,
            },
            status_code=400,
        )

    # 邮箱验证码校验（一次性，校验成功即消费）
    try:
        await verification_code.verify_code(_VERIFY_PURPOSE_REGISTER, addr, code)
    except InvalidCodeError as exc:
        return templates.TemplateResponse(
            request,
            "client/register.html",
            {
                "current_member": None,
                "error": str(exc),
                "next": _safe_next(next),
                "form": form_data,
            },
            status_code=400,
        )

    try:
        payload = MemberRegisterRequest(
            username=username or None,
            mobile=mobile or None,
            email=addr,
            password=password,
            nickname=nickname or None,
        )
        member = await auth_service.register_member(
            session,
            payload,
            source=MemberSource.WEB,
            client_ip=request.client.host if request.client else None,
        )
    except (
        MemberUsernameTakenError,
        MemberMobileTakenError,
        MemberEmailTakenError,
        ValueError,
    ) as exc:
        return templates.TemplateResponse(
            request,
            "client/register.html",
            {
                "current_member": None,
                "error": str(exc),
                "next": _safe_next(next),
                "form": form_data,
            },
            status_code=400,
        )
    await session.commit()

    assert member.id is not None
    await system_notify.notify_event(
        "member.register",
        f"新会员注册：{member.username or member.mobile or member.email}",
        extra={
            "member_id": member.id,
            "ip": request.client.host if request.client else "-",
        },
    )
    response = RedirectResponse(_safe_next(next), status_code=302)
    _set_member_cookies(response, member.id)
    return response


# ---------- 登出 ----------


async def _revoke_member_cookies(request: Request) -> None:
    """把会员 cookie 里的两个 token 加入黑名单；解码失败静默跳过。"""
    for name in (MEMBER_ACCESS_COOKIE_NAME, MEMBER_REFRESH_COOKIE_NAME):
        raw = request.cookies.get(name)
        if not raw:
            continue
        try:
            payload = decode_token(raw)
        except jwt.PyJWTError:
            continue
        await jwt_revoke(payload.jti, payload.exp)


@router.post("/logout", name="client.logout")
async def logout(request: Request) -> Response:
    """登出：吊销 token + 清 cookie。"""
    await _revoke_member_cookies(request)
    response = RedirectResponse("/", status_code=302)
    response.delete_cookie(MEMBER_ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(MEMBER_REFRESH_COOKIE_NAME, path="/api/v1/member-auth")
    return response
