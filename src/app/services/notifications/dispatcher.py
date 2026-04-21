"""通知调度：按 code 查通道 → Feature Flag 闸门 → 分派到对应后端。

缓存：每条通道记录 Redis 60s（`notif:channel:{code}`），avoid 每次发通知都 hit DB。

Feature Flag 规则：
- `notify.<type>` 全局关，整个类型不可发（compliance / 故障用）；
- 通道本身 `enabled=false` → 跳过；
- 两者都通过才下发到后端。
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import replace
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.redis import get_redis
from app.models.notification_channel import NotificationChannel, NotificationType
from app.services.feature_flag import is_enabled
from app.services.notifications.backends import get_handler
from app.services.notifications.base import (
    ChannelNotFoundError,
    ChannelTypeDisabledError,
    NotificationError,
    NotificationPayload,
    NotificationResult,
)

_CACHE_TTL = 60
_CACHE_PREFIX = "notif:channel:"

logger = structlog.get_logger(__name__)


def _cache_key(code: str) -> str:
    return f"{_CACHE_PREFIX}{code}"


async def invalidate(code: str) -> None:
    """通道配置更新后主动清本地缓存。"""
    redis = get_redis()
    with contextlib.suppress(Exception):
        await redis.delete(_cache_key(code))


async def _load_cached(code: str) -> dict[str, Any] | None:
    redis = get_redis()
    try:
        raw = await redis.get(_cache_key(code))
    except Exception:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


async def _write_cache(code: str, payload: dict[str, Any] | None) -> None:
    redis = get_redis()
    blob = json.dumps(payload) if payload is not None else json.dumps({"_missing": True})
    with contextlib.suppress(Exception):
        await redis.set(_cache_key(code), blob, ex=_CACHE_TTL)


async def _load_channel(
    session: AsyncSession,
    code: str,
) -> dict[str, Any] | None:
    """查通道：先 cache，miss 时走 DB；返 None 表示不存在 / 已软删。"""
    cached = await _load_cached(code)
    if cached is not None:
        if cached.get("_missing"):
            return None
        return cached

    stmt = select(NotificationChannel).where(NotificationChannel.code == code)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None or row.deleted_at is not None:
        await _write_cache(code, None)
        return None
    data = {
        "code": row.code,
        "name": row.name,
        "type": row.type.value,
        "enabled": bool(row.enabled),
        "config": dict(row.config or {}),
    }
    await _write_cache(code, data)
    return data


async def channel_enabled(
    session: AsyncSession,
    code: str,
) -> bool:
    """复合判断：通道存在 + enabled + 对应 Feature Flag 开启。

    设计上给模板 / 路由层用，决定是否显示"联系客服（WhatsApp）"之类入口。
    """
    data = await _load_channel(session, code)
    if data is None or not data.get("enabled"):
        return False
    return await is_enabled(session, f"notify.{data['type']}")


async def send(
    session: AsyncSession,
    code: str,
    payload: NotificationPayload,
) -> NotificationResult:
    """按 code 分派到具体后端；失败抛 NotificationError 子类。"""
    data = await _load_channel(session, code)
    if data is None or not data.get("enabled"):
        raise ChannelNotFoundError(code)

    ntype = NotificationType(data["type"])
    if not await is_enabled(session, f"notify.{ntype.value}"):
        raise ChannelTypeDisabledError(ntype.value)

    handler = get_handler(ntype)
    try:
        result = await handler(payload, data["config"])
    except NotificationError:
        raise
    except Exception as exc:
        # 包一层，避免第三方异常泄漏到调用栈
        raise NotificationError(f"通道 {code} 投递异常：{exc}") from exc

    # 结果里塞上 channel_code，方便日志 / 审计
    final = replace(result, channel_code=code)
    logger.info(
        "notify.sent",
        code=code,
        type=ntype.value,
        ok=final.ok,
        provider_ref=final.provider_ref,
    )
    return final
