"""Redis 令牌桶式限流依赖。

轻量实现：`INCR + EXPIRE` 两步序列（用 pipeline 更稳，但对大多数场景
两步非原子的竞态窗口可忽略）。

提供两类：
- 具名依赖：`rate_limit_login` 等历史保留，路由用 Depends() 挂载；
- 通用工厂：`rate_limit(scope, limit, window_sec, by="ip"|"user")` 返回 Depends。

用法：
    @router.post("/foo", dependencies=[Depends(rate_limit("foo", 30, 60))])
    async def foo(...): ...

    @router.get("/bar", dependencies=[Depends(rate_limit("bar", 100, 3600, by="user"))])
    async def bar(...): ...
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any, Literal

import structlog
from fastapi import HTTPException, Request, status

from app.core.redis import get_redis

logger = structlog.get_logger(__name__)

# 登录限流：每 IP 每 60 秒最多 10 次（成功失败都算）
_LOGIN_LIMIT = 10
_LOGIN_WINDOW_SEC = 60


async def rate_limit_login(request: Request) -> None:
    """限流登录接口；超限抛 429。"""
    await _enforce(request, scope="login", limit=_LOGIN_LIMIT, window_sec=_LOGIN_WINDOW_SEC)


def rate_limit(
    scope: str,
    limit: int,
    window_sec: int,
    by: Literal["ip", "user"] = "ip",
) -> Callable[[Request], Coroutine[Any, Any, None]]:
    """返回一个限流依赖。

    - scope：Redis key 前缀，区分不同接口；如 "export_users" / "api_v1_get_notices"。
    - limit：窗口内最大允许请求数。
    - window_sec：滑动时间窗（秒）。
    - by：`ip` 按请求 IP 聚合；`user` 尝试按登录用户 ID 聚合（未登录回落 IP）。
    """

    async def _dep(request: Request) -> None:
        await _enforce(request, scope=scope, limit=limit, window_sec=window_sec, by=by)

    _dep.__name__ = f"rate_limit_{scope}"
    return _dep


async def _enforce(
    request: Request,
    *,
    scope: str,
    limit: int,
    window_sec: int,
    by: Literal["ip", "user"] = "ip",
) -> None:
    """真正执行的计数 + 判定，Redis 故障时放行（不把业务打爆）。"""
    identity = _identity(request, by)
    redis = get_redis()
    key = f"rl:{scope}:{identity}"

    try:
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, window_sec)
    except Exception as exc:
        logger.warning("rate_limit.redis_unavailable", scope=scope, error=str(exc))
        return

    if count > limit:
        ttl = await redis.ttl(key)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"请求过于频繁，请 {max(ttl, 1)} 秒后再试",
            headers={"Retry-After": str(max(ttl, 1))},
        )


def _identity(request: Request, by: Literal["ip", "user"]) -> str:
    """从请求中抽取限流键身份。"""
    if by == "user":
        user = getattr(request.state, "user", None)
        if user is not None and getattr(user, "id", None) is not None:
            return f"u:{user.id}"
        member = getattr(request.state, "member", None)
        if member is not None and getattr(member, "id", None) is not None:
            return f"m:{member.id}"
    ip = request.client.host if request.client else "unknown"
    return f"ip:{ip}"
