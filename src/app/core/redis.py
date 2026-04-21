"""Redis 异步客户端单例。

用于限流计数器、Casbin 黑名单、缓存等；所有这些业务共享一个连接池。
"""

from dataclasses import dataclass

import redis.asyncio as redis_async

from app.core.config import get_settings


@dataclass
class _RedisState:
    """进程级 Redis 客户端状态容器；封装避免裸 global。"""

    client: redis_async.Redis | None = None


_state = _RedisState()


def get_redis() -> redis_async.Redis:
    """懒加载 Redis 客户端；decode_responses=True 便于直接拿到 str。"""
    if _state.client is None:
        settings = get_settings()
        _state.client = redis_async.from_url(
            settings.redis_url,
            decode_responses=True,
            encoding="utf-8",
        )
    return _state.client


async def dispose_redis() -> None:
    """关闭 Redis 连接池；供应用关闭钩子与测试 fixture 使用。"""
    if _state.client is not None:
        await _state.client.aclose()
    _state.client = None
