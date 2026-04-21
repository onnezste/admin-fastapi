"""账号失败锁定：按 (账号类型 + 账号标识) 计数；到阈值就锁一段时间。

与 IP 限流（`app/api/rate_limit.py`）互补：
- IP 限流防同 IP 暴破多个账号；
- 账号锁定防同一账号被撞库/暴破（哪怕攻击者轮询 IP）。

存储：Redis 两把键
- fail 计数器：`auth:fail:{account_type}:{identifier}`，TTL = FAIL_WINDOW
- 锁定标记 ：`auth:lock:{account_type}:{identifier}`，TTL = LOCK_DURATION

判断顺序在 service 层：
    if is_locked: 直接拒
    尝试验证密码
    密码错 → record_failure；如果计数 ≥ 阈值 → lock
    密码对 → clear_failures（清零）
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass

from app.core.redis import get_redis

# 默认策略（MVP：硬编码；要动态就搬 settings）
_MAX_FAILURES = 5
_FAIL_WINDOW_SEC = 15 * 60  # 15 分钟内累计 5 次失败就锁
_LOCK_DURATION_SEC = 30 * 60  # 锁 30 分钟


@dataclass(frozen=True)
class LockoutConfig:
    """策略参数；方便测试覆盖 / 按需外置配置。"""

    max_failures: int = _MAX_FAILURES
    fail_window_sec: int = _FAIL_WINDOW_SEC
    lock_duration_sec: int = _LOCK_DURATION_SEC


_DEFAULT = LockoutConfig()


def _fail_key(account_type: str, identifier: str) -> str:
    return f"auth:fail:{account_type}:{identifier}"


def _lock_key(account_type: str, identifier: str) -> str:
    return f"auth:lock:{account_type}:{identifier}"


async def is_locked(account_type: str, identifier: str) -> int:
    """返回剩余锁定秒数；0 表示未锁定。"""
    redis = get_redis()
    ttl = int(await redis.ttl(_lock_key(account_type, identifier)))
    return max(0, ttl)


async def record_failure(
    account_type: str,
    identifier: str,
    *,
    config: LockoutConfig = _DEFAULT,
) -> int:
    """失败计数 + 到阈值自动加锁；返回当前累计失败次数。

    Redis 不可用时返回 0（放行），避免把登录打爆。
    """
    redis = get_redis()
    key = _fail_key(account_type, identifier)
    try:
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, config.fail_window_sec)
        if count >= config.max_failures:
            await redis.set(
                _lock_key(account_type, identifier),
                "1",
                ex=config.lock_duration_sec,
            )
            # 触发锁定后把 fail 计数清掉，避免解锁后一次错就又锁
            await redis.delete(key)
        return int(count)
    except Exception:  # Redis 挂了宁可放行
        return 0


async def clear_failures(account_type: str, identifier: str) -> None:
    """登录成功调用：清零失败计数与锁定标记。"""
    redis = get_redis()
    with contextlib.suppress(Exception):
        await redis.delete(
            _fail_key(account_type, identifier),
            _lock_key(account_type, identifier),
        )
