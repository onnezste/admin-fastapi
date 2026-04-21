"""C 端会员鉴权 JSON API。

面向移动端 / SPA / 第三方客户端；后台管理员不要用这组接口。
Token 下发同样走 HttpOnly Cookie（默认）；如果客户端不方便读 Cookie，
可以从响应体里拿 `access_token` 放 Authorization 头。
"""

from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.rate_limit import rate_limit, rate_limit_login
from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import (
    TokenType,
    create_access_token,
    create_refresh_token,
    decode_token,
)
from app.models.member import MemberSource
from app.portals.client.deps import (
    MEMBER_ACCESS_COOKIE_NAME,
    MEMBER_REFRESH_COOKIE_NAME,
    MEMBER_TOKEN_SCOPE,
    CurrentMemberAPI,
)
from app.repositories import member as member_repo
from app.schemas.auth import ForgotPasswordRequest, ResetPasswordRequest
from app.schemas.member_auth import (
    MemberLoginRequest,
    MemberMeResponse,
    MemberPasswordChangeRequest,
    MemberProfileUpdateRequest,
    MemberRegisterRequest,
    MemberTokenPair,
)
from app.services import member_auth as auth_service
from app.services import password_reset as reset_service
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
    MemberPasswordMismatchError,
)
from app.services.password_reset import InvalidResetTokenError
from app.tasks import send_email

router = APIRouter(prefix="/member-auth", tags=["member-auth"])


def _conflict_from(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))


def _set_member_cookies(response: Response, member_id: int) -> MemberTokenPair:
    """下发双 token cookie 并构造响应体。"""
    settings = get_settings()
    extra = {"scope": MEMBER_TOKEN_SCOPE}
    access = create_access_token(member_id, extra_claims=extra)
    refresh = create_refresh_token(member_id)
    response.set_cookie(
        key=MEMBER_ACCESS_COOKIE_NAME,
        value=access,
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )
    response.set_cookie(
        key=MEMBER_REFRESH_COOKIE_NAME,
        value=refresh,
        max_age=settings.refresh_token_expire_days * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/api/v1/member-auth",
    )
    return MemberTokenPair(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.post(
    "/register",
    response_model=MemberTokenPair,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("member_register", limit=5, window_sec=3600))],
)
async def register(
    payload: MemberRegisterRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberTokenPair:
    try:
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
    ) as exc:
        raise _conflict_from(exc) from exc
    await session.commit()
    assert member.id is not None
    return _set_member_cookies(response, member.id)


@router.post(
    "/login",
    response_model=MemberTokenPair,
    dependencies=[Depends(rate_limit_login)],
)
async def login(
    payload: MemberLoginRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberTokenPair:
    try:
        member = await auth_service.authenticate_member(
            session,
            payload.login,
            payload.password,
            client_ip=request.client.host if request.client else None,
        )
    except MemberInvalidCredentialsError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except MemberAccountInactiveError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except MemberAccountLockedError as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_sec)},
        ) from exc
    await session.commit()
    assert member.id is not None
    return _set_member_cookies(response, member.id)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> None:
    response.delete_cookie(MEMBER_ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(MEMBER_REFRESH_COOKIE_NAME, path="/api/v1/member-auth")


@router.post("/refresh", response_model=MemberTokenPair)
async def refresh(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberTokenPair:
    """用 refresh_token 换新的 access / refresh（token rotation）。"""
    raw = request.cookies.get(MEMBER_REFRESH_COOKIE_NAME)
    if not raw:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="缺少 refresh token")
    try:
        payload = decode_token(raw)
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="refresh token 无效") from exc
    if payload.type != TokenType.REFRESH:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="token 类型错误")
    member = await member_repo.get_by_id(session, int(payload.sub))
    if member is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="账号不存在")
    assert member.id is not None
    return _set_member_cookies(response, member.id)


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
    """申请重置会员密码。账号是否存在都返相同文案。"""
    member = await member_repo.get_by_login(session, payload.email)
    if member is not None and member.password_hash:
        raw = await reset_service.issue_token_for_member(
            session,
            member,
            requested_ip=request.client.host if request.client else None,
        )
        await session.commit()
        settings = get_settings()
        link = f"{settings.site_url}/reset-password?token={raw}"
        subject, html, text = render_email(
            "password_reset_member",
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
async def reset_password_api(
    payload: ResetPasswordRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """用 token 重置会员密码。"""
    try:
        await reset_service.reset_member_password(session, payload.token, payload.new_password)
    except InvalidResetTokenError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()


@router.get("/me", response_model=MemberMeResponse)
async def me(current: CurrentMemberAPI) -> MemberMeResponse:
    return MemberMeResponse.model_validate(current)


@router.patch("/me", response_model=MemberMeResponse)
async def update_me(
    payload: MemberProfileUpdateRequest,
    current: CurrentMemberAPI,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberMeResponse:
    try:
        member = await auth_service.update_profile(session, current, payload)
    except MemberEmailTakenError as exc:
        raise _conflict_from(exc) from exc
    await session.commit()
    return MemberMeResponse.model_validate(member)


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: MemberPasswordChangeRequest,
    current: CurrentMemberAPI,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await auth_service.change_password(session, current, payload)
    except MemberPasswordMismatchError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
