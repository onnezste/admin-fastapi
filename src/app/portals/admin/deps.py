"""Admin portal 专属依赖：未登录时 **302 到 /admin/login**，不返 401。

与 `api/deps.py` 的区别：
- API 依赖失败抛 HTTPException；
- portal 依赖失败抛 Starlette RedirectResponse（FastAPI 会正确透传）。
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.db import get_session
from app.core.security import TokenType, decode_token, jwt_is_revoked
from app.models.user import User, UserStatus
from app.rbac import get_enforcer


class _RedirectToLogin(HTTPException):
    """自定义异常，路由层会转换成 302 到 /admin/login。

    用 HTTPException 子类是为了让 FastAPI 的异常链自然处理；main.py 里
    注册一个 handler 把它转成 RedirectResponse。
    """

    def __init__(self, next_path: str) -> None:
        super().__init__(
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            detail="未登录",
            headers={"Location": f"/admin/login?next={next_path}"},
        )


async def resolve_admin_user(
    session: AsyncSession,
    token: str | None,
) -> User | None:
    """纯函数版鉴权：给定 cookie 原文，返回用户或 None。
    不抛异常，不关心 request / redirect —— 便于 login_page 这种需要判断
    "真的已登录吗"的场景复用同一套链条，防重定向死循环。
    """
    if not token:
        return None
    try:
        payload = decode_token(token)
    except jwt.PyJWTError:
        return None
    if payload.type != TokenType.ACCESS:
        return None
    if await jwt_is_revoked(payload.jti):
        return None
    user = await session.get(User, int(payload.sub))
    if user is None or user.deleted_at is not None or user.status != UserStatus.ACTIVE:
        return None
    return user


async def get_admin_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    """SSR 版 current_user：未登录/凭证无效/停用 → 302 到登录页。"""
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    user = await resolve_admin_user(session, token)
    if user is None:
        raise _RedirectToLogin(request.url.path)
    return user


AdminUser = Annotated[User, Depends(get_admin_user)]


def admin_require_perm(code: str) -> Callable[[User], Awaitable[User]]:
    """Admin SSR 版权限门禁：无权抛 403（portal 里常见做法是渲染一个 403 页面，
    本项目 v1 先走 FastAPI 默认 403 JSON，后续有需要再接管）。"""

    async def checker(user: AdminUser) -> User:
        enforcer = await get_enforcer()
        if not enforcer.enforce(str(user.id), code, "allow"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=f"无权限访问：{code}")
        return user

    return checker


def redirect_to_login_handler(_request: Request, exc: _RedirectToLogin) -> RedirectResponse:
    """main.py 会用这个 handler 把 _RedirectToLogin 转成 302。"""
    location = exc.headers["Location"] if exc.headers else "/admin/login"
    return RedirectResponse(location, status_code=status.HTTP_302_FOUND)
