"""FastAPI 通用依赖：取出当前登录用户 + 权限校验。

约定：
- JWT 承载于 **HttpOnly Cookie**（SSR + API 同源时天然兼容）；
- 兼容 `Authorization: Bearer <token>` 头，供 API 客户端使用；
- 失败一律返回 401（未登录）或 403（有登录但无权限）。

SSR portal 需要"未登录时 302 到 /login"的不同行为；那套依赖放在
`portals/<name>/deps.py` 里，不放这里。
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.security import TokenType, decode_token, jwt_is_revoked
from app.models.user import User, UserStatus
from app.rbac import get_enforcer

ACCESS_COOKIE_NAME = "access_token"
REFRESH_COOKIE_NAME = "refresh_token"


def _extract_token(request: Request) -> str | None:
    """按优先级取 token：Cookie > Authorization 头。"""
    cookie_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if cookie_token:
        return cookie_token
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        return auth_header[len("Bearer ") :]
    return None


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    """解析 JWT 并从 DB 加载当前用户；失败统一 401。"""
    token = _extract_token(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="未登录")

    try:
        payload = decode_token(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="凭证无效") from exc

    if payload.type != TokenType.ACCESS:
        # refresh token 不允许直接访问业务接口
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="token 类型错误")

    if await jwt_is_revoked(payload.jti):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="凭证已吊销")

    user_id = int(payload.sub)
    user = await session.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="用户不存在")
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="用户已停用或锁定")

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_perm(code: str) -> Callable[[User], Awaitable[User]]:
    """构造一个权限校验依赖：传入权限码，返回 FastAPI 依赖函数。

    用法：
        @router.get("/users", dependencies=[Depends(require_perm("system:user:list"))])
        async def list_users(...): ...
    """

    async def checker(user: CurrentUser) -> User:
        enforcer = await get_enforcer()
        if not enforcer.enforce(str(user.id), code, "allow"):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail=f"无权限访问：{code}",
            )
        return user

    return checker
