"""JWT 吊销黑名单：登出 / 改密 / 账号停用时把 jti 登记到 Redis。

存储：`jwt:blacklist:{jti}` → "1"，TTL 取与 token 剩余寿命等值
（token 自己过期后条目也跟着失效，不会积压）。

decode 完 token 后调用 `is_revoked(jti)` —— 放在 API deps / portal deps 里。
"""

import contextlib
from datetime import UTC, datetime

from app.core.redis import get_redis


def _key(jti: str) -> str:
    return f"jwt:blacklist:{jti}"


async def revoke(jti: str, expires_at: datetime) -> None:
    """把一个 jti 登记为已吊销。

    TTL 计算：token 过期时间 - 当前，取正数（过期的 token 不用登记）。
    Redis 不可用时静默失败，避免登出动作 500（用户最多多活到 token 自然过期）。
    """
    now = datetime.now(UTC)
    delta_sec = int((expires_at - now).total_seconds())
    if delta_sec <= 0:
        return
    redis = get_redis()
    with contextlib.suppress(Exception):
        await redis.set(_key(jti), "1", ex=delta_sec)


async def is_revoked(jti: str) -> bool:
    """True 表示已吊销。Redis 不可用时返 False（放行），避免全站打不开。"""
    redis = get_redis()
    try:
        return int(await redis.exists(_key(jti))) > 0
    except Exception:
        return False
