"""邮箱 / 手机号验证码发放与校验。

Redis 存储：
- `verify:{purpose}:code:{address}`  = 6 位数字；TTL 10 分钟
- `verify:{purpose}:cd:{address}`    = 发送冷却锁；TTL 60 秒（两次发送之间）
- `verify:{purpose}:tries:{address}` = 累计错误次数；达到上限销毁 code，避免暴力枚举

设计：
- 用途用 `purpose` 区分（register / reset_password / change_email 等），彼此不冲突；
- `issue_code` 返回明文给调用方去发邮件/短信；DB 不留明文；
- `verify_code` 成功即消费 code（一次性），避免重放；
- 密码学强度：`secrets.randbelow` 够；6 位对抗暴力靠 N 次上限而非熵。
"""

from __future__ import annotations

import contextlib
import secrets

from app.core.redis import get_redis

_PREFIX = "verify"
_CODE_TTL_SEC = 600  # 10 min
_SEND_COOLDOWN_SEC = 60  # 两次发送最短间隔
_MAX_VERIFY_TRIES = 5


class VerificationError(Exception):
    """验证码相关错误基类。"""


class SendCooldownError(VerificationError):
    """离上次发送不到 60s。"""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"请等待 {retry_after} 秒后再申请")
        self.retry_after = retry_after


class InvalidCodeError(VerificationError):
    """验证码不存在 / 过期 / 错误。"""


def _code_key(purpose: str, address: str) -> str:
    return f"{_PREFIX}:{purpose}:code:{address.lower()}"


def _cd_key(purpose: str, address: str) -> str:
    return f"{_PREFIX}:{purpose}:cd:{address.lower()}"


def _tries_key(purpose: str, address: str) -> str:
    return f"{_PREFIX}:{purpose}:tries:{address.lower()}"


async def issue_code(purpose: str, address: str) -> str:
    """颁发一个 6 位数字验证码，落 Redis 并返回明文。

    - 若离上次发送不足 60s，抛 `SendCooldownError`；
    - 覆盖旧 code（即便还没过期）；新 code TTL 重置为 10 分钟；
    - 同时重置错误计数器。
    """
    redis = get_redis()
    cd_k = _cd_key(purpose, address)

    ttl = await redis.ttl(cd_k)
    if ttl > 0:
        raise SendCooldownError(retry_after=ttl)

    code = f"{secrets.randbelow(1_000_000):06d}"
    await redis.setex(_code_key(purpose, address), _CODE_TTL_SEC, code)
    await redis.setex(cd_k, _SEND_COOLDOWN_SEC, "1")
    with contextlib.suppress(Exception):
        await redis.delete(_tries_key(purpose, address))
    return code


async def verify_code(purpose: str, address: str, code: str) -> None:
    """校验并消费一次性 code。

    - 不存在 / 过期 / 错误 → `InvalidCodeError`；
    - 错误次数达到 5 次 → 立即销毁 code，阻断暴力枚举；
    - 成功 → 删除 code（一次性）。
    """
    redis = get_redis()
    stored_raw = await redis.get(_code_key(purpose, address))
    if stored_raw is None:
        raise InvalidCodeError("验证码不存在或已过期")

    stored = stored_raw.decode() if isinstance(stored_raw, bytes) else stored_raw
    if stored != (code or "").strip():
        # 错误计数累加；达到上限就销毁 code
        tries = await redis.incr(_tries_key(purpose, address))
        if tries == 1:
            await redis.expire(_tries_key(purpose, address), _CODE_TTL_SEC)
        if tries >= _MAX_VERIFY_TRIES:
            await redis.delete(_code_key(purpose, address))
            raise InvalidCodeError("错误次数过多，请重新获取验证码")
        raise InvalidCodeError("验证码错误")

    # 成功：消费 + 清理
    await redis.delete(_code_key(purpose, address))
    with contextlib.suppress(Exception):
        await redis.delete(_tries_key(purpose, address))
