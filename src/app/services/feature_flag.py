"""Feature flag 评估 + 缓存。

典型用法：
    if await is_enabled("auth.oauth_wechat"):
        ... 提供微信扫码登录入口

带灰度：
    if await is_enabled("dashboard.v2", subject=str(current_user.id)):
        ... 这个用户进入 V2 版仪表盘

缓存：每个 code 的 FeatureFlag 行被 Redis 缓存 60s（`featflag:{code}`），
任何写入都会 `invalidate(code)` 主动清除。
"""

from __future__ import annotations

import contextlib
import hashlib
import json

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.redis import get_redis
from app.models.feature_flag import FeatureFlag

_CACHE_TTL = 60
_CACHE_PREFIX = "featflag:"


def _cache_key(code: str) -> str:
    return f"{_CACHE_PREFIX}{code}"


async def _load_from_cache(code: str) -> dict[str, object] | None:
    """Redis 命中返 dict；失败或未命中返 None（让上层退回 DB）。"""
    redis = get_redis()
    try:
        raw = await redis.get(_cache_key(code))
    except Exception:
        return None
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    return None


async def _save_to_cache(code: str, flag: FeatureFlag | None) -> None:
    """把行状态或"不存在"的标记存入缓存；Redis 挂了静默忽略。"""
    redis = get_redis()
    payload: dict[str, object]
    if flag is None:
        payload = {"exists": False}
    else:
        payload = {
            "exists": True,
            "enabled": bool(flag.enabled),
            "rollout_percent": int(flag.rollout_percent),
        }
    with contextlib.suppress(Exception):
        await redis.set(_cache_key(code), json.dumps(payload), ex=_CACHE_TTL)


async def invalidate(code: str) -> None:
    """主动清缓存；改完 flag 后调用。"""
    redis = get_redis()
    with contextlib.suppress(Exception):
        await redis.delete(_cache_key(code))


def _rollout_matches(code: str, subject: str, percent: int) -> bool:
    """稳定分桶：同一 (code, subject) 组合永远同一结果。

    用 SHA-1 前 8 字节折成 int；百分比越高分桶越大。
    """
    if percent <= 0:
        return False
    if percent >= 100:
        return True
    h = hashlib.sha1(f"{code}:{subject}".encode(), usedforsecurity=False).digest()
    bucket = int.from_bytes(h[:4], "big") % 100
    return bucket < percent


async def is_enabled(
    session: AsyncSession | None,
    code: str,
    *,
    subject: str | None = None,
) -> bool:
    """Flag 是否对当前主体开启。

    传 session 时走 DB；不传则只用缓存（用于模板层懒评估，避免 Jinja 异步 DB 调用）。
    未命中 / 没 session 时一律返 False（保守）。
    """
    cached = await _load_from_cache(code)
    if cached is None and session is not None:
        stmt = select(FeatureFlag).where(FeatureFlag.code == code)
        flag = (await session.execute(stmt)).scalar_one_or_none()
        await _save_to_cache(code, flag)
        cached = {
            "exists": flag is not None,
            "enabled": bool(flag.enabled) if flag else False,
            "rollout_percent": int(flag.rollout_percent) if flag else 0,
        }

    if not cached or not cached.get("exists"):
        return False
    if not cached.get("enabled"):
        return False
    raw_percent = cached.get("rollout_percent") or 0
    percent = int(raw_percent) if isinstance(raw_percent, int) else 0
    if subject is None:
        return percent >= 100  # 无主体只允许全量开启
    return _rollout_matches(code, subject, percent)
