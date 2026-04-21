"""鉴权 endpoints：/login / /logout / /refresh / /me。

设计：
- 登录成功把 access + refresh token 写入 HttpOnly Cookie（SSR 同源天然携带）；
- 同时在 JSON body 返回 tokens，给纯 API 客户端使用；
- /refresh 用 refresh token 换新 pair（rotation），降低泄露风险；
- 登出清 cookie；
- /me 返回当前登录用户基本档案，供前端判断登录态与渲染用户栏。
"""

from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME, CurrentUser
from app.api.rate_limit import rate_limit_login
from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import (
    TokenType,
    create_access_token,
    create_refresh_token,
    decode_token,
    jwt_revoke,
)
from app.models.user import User, UserStatus
from app.schemas.auth import (
    CurrentUserResponse,
    ForgotPasswordRequest,
    LoginRequest,
    ResetPasswordRequest,
    TokenPair,
)
from app.schemas.me import PasswordChangeRequest, ProfileUpdateRequest
from app.services import account as account_service
from app.services import audit as audit_service
from app.services import password_reset as reset_service
from app.services.account import SamePasswordError, WrongOldPasswordError
from app.services.auth import (
    AccountInactiveError,
    AccountLockedError,
    InvalidCredentialsError,
    authenticate,
)
from app.services.email_templates import render_email
from app.services.password_reset import InvalidResetTokenError
from app.tasks import send_email

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    """把双 token 写入 HttpOnly Cookie，开发/生产共用。"""
    settings = get_settings()
    access_max_age = settings.access_token_expire_minutes * 60
    refresh_max_age = settings.refresh_token_expire_days * 24 * 3600

    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        max_age=access_max_age,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=refresh_max_age,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        # 刷新 token 只给 /auth/refresh 路径使用，降低暴露面
        path="/api/v1/auth",
    )


@router.post(
    "/login",
    response_model=TokenPair,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(rate_limit_login)],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenPair:
    """用户名/密码登录；成功下发 Cookie + 返回 tokens。

    限流：IP 每分钟 10 次（成功失败都算）。
    审计：登录成功 / 失败 / 停用账号尝试 三种都留痕。
    """
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    try:
        user = await authenticate(
            session,
            payload.username,
            payload.password,
            client_ip=client_ip,
        )
    except InvalidCredentialsError as exc:
        # 登录失败独立记审计（主事务即将 rollback）
        await audit_service.log_independent(
            "login.failure",
            actor_username=payload.username,
            ip=client_ip,
            user_agent=user_agent,
            detail="用户名或密码错误",
        )
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    except AccountInactiveError as exc:
        await audit_service.log_independent(
            "login.failure",
            actor_username=payload.username,
            ip=client_ip,
            user_agent=user_agent,
            detail="账号已停用或锁定",
        )
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except AccountLockedError as exc:
        await audit_service.log_independent(
            "login.failure",
            actor_username=payload.username,
            ip=client_ip,
            user_agent=user_agent,
            detail=f"账号锁定中（剩余 {exc.retry_after_sec}s）",
        )
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_sec)},
        ) from exc

    # 登录成功：与用户 last_login_at 更新同事务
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

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)
    _set_auth_cookies(response, access_token, refresh_token)

    settings = get_settings()
    return TokenPair(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.access_token_expire_minutes * 60,
    )


async def _revoke_tokens_from_cookies(request: Request) -> None:
    """尽力把 Cookie 里的 access + refresh token 加入黑名单；失败静默。"""
    for cookie_name in (ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME):
        raw = request.cookies.get(cookie_name)
        if not raw:
            continue
        try:
            payload = decode_token(raw)
        except jwt.PyJWTError:
            continue
        await jwt_revoke(payload.jti, payload.exp)


@router.post("/logout", status_code=status.HTTP_200_OK)
async def logout(request: Request, response: Response) -> dict[str, str]:
    """登出：吊销 cookie 里携带的 token（access + refresh）+ 清 cookie。"""
    await _revoke_tokens_from_cookies(request)
    response.delete_cookie(ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(REFRESH_COOKIE_NAME, path="/api/v1/auth")
    return {"detail": "已登出"}


def _extract_refresh_token(request: Request) -> str | None:
    """按 Cookie > Authorization Bearer 顺序取 refresh token。"""
    token = request.cookies.get(REFRESH_COOKIE_NAME)
    if token:
        return token
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[len("Bearer ") :]
    return None


@router.post("/refresh", response_model=TokenPair)
async def refresh_tokens(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenPair:
    """用 refresh token 换新的 access + refresh pair（rotation 策略）。

    - cookie 里的 refresh token 无效 / 过期 / 用户停用 → 401；
    - 成功会**同时**旋转两个 token——旧 refresh 即使泄露也只有一次机会；
    - 新 pair 会再次下发到 HttpOnly Cookie 并在 JSON body 返回。
    """
    token = _extract_refresh_token(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="缺少 refresh token")

    try:
        payload = decode_token(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, detail="refresh token 无效或已过期"
        ) from exc

    if payload.type != TokenType.REFRESH:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="token 类型错误，需要 refresh token",
        )

    user = await session.get(User, int(payload.sub))
    if user is None or user.deleted_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="用户不存在")
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="用户已停用或锁定")

    assert user.id is not None
    new_access = create_access_token(user.id)
    new_refresh = create_refresh_token(user.id)
    _set_auth_cookies(response, new_access, new_refresh)

    settings = get_settings()
    return TokenPair(
        access_token=new_access,
        refresh_token=new_refresh,
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.get("/me", response_model=CurrentUserResponse)
async def me(user: CurrentUser) -> CurrentUserResponse:
    """返回当前登录用户基本档案。未登录 401 由依赖抛出。"""
    assert user.id is not None
    return CurrentUserResponse(
        id=user.id,
        username=user.username,
        real_name=user.real_name,
        nickname=user.nickname,
        email=user.email,
        avatar_url=user.avatar_url,
    )


# ---------- 忘记 / 重置密码 ----------


_FORGOT_OK_MSG = "如果该邮箱已注册，我们已发送重置链接"


@router.post(
    "/forgot-password",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit_login)],
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, str]:
    """申请重置后台账号密码。

    无论邮箱是否存在一律返 202 + 相同文案，防止账号枚举。
    如果命中有效用户，异步发送带一次性 token 的邮件。
    """
    from app.repositories import user as user_repo  # noqa: PLC0415

    user = await user_repo.get_by_email(session, payload.email)
    if user is not None and user.status == UserStatus.ACTIVE:
        client_ip = request.client.host if request.client else None
        raw = await reset_service.issue_token_for_user(session, user, requested_ip=client_ip)
        await session.commit()
        settings = get_settings()
        link = f"{settings.site_url}/admin/reset-password?token={raw}"
        subject, html, text = render_email(
            "password_reset_user",
            site_name=settings.app_name,
            reset_link=link,
            valid_hours=1,
        )
        await send_email.kiq(
            to=payload.email,
            subject=subject,
            body_html=html,
            body_text=text,
        )
    return {"detail": _FORGOT_OK_MSG}


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    payload: ResetPasswordRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """用一次性 token 重置后台账号密码。"""
    try:
        await reset_service.reset_user_password(session, payload.token, payload.new_password)
    except InvalidResetTokenError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()


@router.patch("/me", response_model=CurrentUserResponse)
async def update_my_profile(
    payload: ProfileUpdateRequest,
    user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CurrentUserResponse:
    """当前用户改自己的档案字段。"""
    updated = await account_service.update_profile(session, user, payload)
    await session.commit()
    assert updated.id is not None
    return CurrentUserResponse(
        id=updated.id,
        username=updated.username,
        real_name=updated.real_name,
        nickname=updated.nickname,
        email=updated.email,
        avatar_url=updated.avatar_url,
    )


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_my_password(
    payload: PasswordChangeRequest,
    user: CurrentUser,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """当前用户改密；需提供正确的老密码。"""
    try:
        await account_service.change_password(session, user, payload)
    except WrongOldPasswordError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except SamePasswordError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    assert user.id is not None
    await audit_service.log(
        session,
        "password.change",
        actor_user_id=user.id,
        actor_username=user.username,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    await session.commit()
    # 改密后吊销当前会话所有 token，强制用新密码重新登录
    await _revoke_tokens_from_cookies(request)
