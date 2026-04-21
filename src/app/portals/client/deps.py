"""C 端 portal 依赖：会员 Cookie 解析 + 登录门禁。

Cookie 策略：
- `member_access_token` / `member_refresh_token`，HttpOnly + SameSite=Lax；
- Token 内 `scope=member`，与后台 user token 区分，避免互串。

门禁分两档：
- `CurrentMember` / `MemberRequired`：强制登录，未登录 302 到 /login；
- `OptionalMember`：可匿名，未登录时为 None（用于首页等既可匿名也可登录的页面）。
"""

from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse

from app.core.db import get_session
from app.core.security import TokenType, decode_token, jwt_is_revoked
from app.models.member import Member, MemberStatus

MEMBER_ACCESS_COOKIE_NAME = "member_access_token"
MEMBER_REFRESH_COOKIE_NAME = "member_refresh_token"
MEMBER_TOKEN_SCOPE = "member"  # noqa: S105 - 非敏感值，JWT scope 标识


class _RedirectToLogin(HTTPException):
    """登录所需跳转异常；main.py 注册 handler 转成 302 到 /login。"""

    def __init__(self, next_path: str) -> None:
        super().__init__(
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            detail="未登录",
            headers={"Location": f"/login?next={next_path}"},
        )


def _extract_token(request: Request) -> str | None:
    """只从 Cookie 读，C 端不接 Bearer header（防止 XSS 被偷 token 再滥用）。"""
    return request.cookies.get(MEMBER_ACCESS_COOKIE_NAME)


async def _load_member_from_token(
    token: str,
    session: AsyncSession,
) -> Member | None:
    """解 token → 拿 member。任何失败都返 None；由调用方决定是跳转还是返 None。"""
    try:
        payload = decode_token(token)
    except jwt.PyJWTError:
        return None
    # 逐条校验，任一失败立即拒绝
    failed = (
        payload.type != TokenType.ACCESS
        or payload.scope != MEMBER_TOKEN_SCOPE
        or await jwt_is_revoked(payload.jti)
    )
    if failed:
        return None
    member = await session.get(Member, int(payload.sub))
    if member is None or member.deleted_at is not None:
        return None
    if member.status != MemberStatus.ACTIVE:
        return None
    return member


async def get_optional_member(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Member | None:
    """匿名可访问页面使用：未登录返 None。"""
    token = _extract_token(request)
    if not token:
        return None
    return await _load_member_from_token(token, session)


async def get_current_member(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Member:
    """强制登录页面使用；未登录 302 到 /login。"""
    token = _extract_token(request)
    next_path = request.url.path
    if not token:
        raise _RedirectToLogin(next_path)
    member = await _load_member_from_token(token, session)
    if member is None:
        raise _RedirectToLogin(next_path)
    return member


async def get_current_member_api(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Member:
    """JSON API 版：未登录 / 无效抛 401；不跳转。"""
    token = _extract_token(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="未登录")
    member = await _load_member_from_token(token, session)
    if member is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="凭证无效或账号异常")
    return member


OptionalMember = Annotated[Member | None, Depends(get_optional_member)]
CurrentMember = Annotated[Member, Depends(get_current_member)]
CurrentMemberAPI = Annotated[Member, Depends(get_current_member_api)]


def redirect_to_login_handler(_request: Request, exc: _RedirectToLogin) -> RedirectResponse:
    """main.py 注册用。"""
    location = exc.headers["Location"] if exc.headers else "/login"
    return RedirectResponse(location, status_code=status.HTTP_302_FOUND)
