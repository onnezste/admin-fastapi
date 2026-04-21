"""JWT 签发与校验。

设计：
- 双 Token 模式：access token 短期（15 min）+ refresh token 长期（7 day）；
- access token 里塞 `sub`（用户 ID）、`type=access`、`jti`（唯一 ID，便于黑名单）；
- refresh token 只塞 `sub` + `type=refresh` + `jti`；
- 所有 token 走 HS256 对称签名，密钥来自 `Settings.app_secret_key`。

使用约定：
- 业务代码只调 `create_access_token` / `create_refresh_token` / `decode_token`；
- `decode_token` 校验签名 + 过期，解出 `TokenPayload` dataclass。
"""

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import uuid4

import jwt
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings


class TokenType(StrEnum):
    """Token 类型枚举；写入 `type` claim，用于区分用途。"""

    ACCESS = "access"
    REFRESH = "refresh"


class TokenPayload(BaseModel):
    """解码后的 JWT 负载。

    字段对应 JWT RFC 7519 标准 claim 与自定义 claim：
    - `sub`：用户 ID（字符串，JWT 要求 sub 是字符串）；
    - `type`：ACCESS 或 REFRESH；
    - `jti`：唯一 ID，便于后续加入 Redis 黑名单；
    - `iat` / `exp`：标准时间 claim，自动转 datetime。
    """

    model_config = ConfigDict(frozen=True)

    sub: str = Field(description="主体标识；此系统用用户 ID 的字符串形式")
    type: TokenType = Field(description="Token 类型：access / refresh")
    jti: str = Field(description="JWT 唯一 ID；用于黑名单吊销")
    iat: datetime = Field(description="签发时间（UTC）")
    exp: datetime = Field(description="过期时间（UTC）")
    scope: str | None = Field(
        default=None,
        description="可选作用域；后台用户 token 不带，C 端会员 token 带 'member'",
    )


def _now() -> datetime:
    """取当前 UTC 时间；抽函数便于测试 freeze。"""
    return datetime.now(UTC)


def _encode(
    subject: str | int,
    token_type: TokenType,
    expires_delta: timedelta,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """生成 JWT。内部工具，外部走 create_access_token / create_refresh_token。"""
    settings = get_settings()
    issued_at = _now()
    expire_at = issued_at + expires_delta

    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": token_type.value,
        "jti": uuid4().hex,
        "iat": issued_at,
        "exp": expire_at,
    }
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(
        payload,
        settings.app_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )


def create_access_token(
    subject: str | int,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """签发 access token；`subject` 通常传 user.id。"""
    settings = get_settings()
    delta = timedelta(minutes=settings.access_token_expire_minutes)
    return _encode(subject, TokenType.ACCESS, delta, extra_claims)


def create_refresh_token(subject: str | int) -> str:
    """签发 refresh token；不支持 extra_claims，保持载荷最小。"""
    settings = get_settings()
    delta = timedelta(days=settings.refresh_token_expire_days)
    return _encode(subject, TokenType.REFRESH, delta)


def decode_token(token: str) -> TokenPayload:
    """校验签名 + 过期，返回 TokenPayload。

    失败场景（签名错 / 过期 / 格式非法）统一抛 `jwt.PyJWTError` 的子类异常，
    上层中间件捕获并映射为 401。
    """
    settings = get_settings()
    raw: dict[str, Any] = jwt.decode(
        token,
        settings.app_secret_key.get_secret_value(),
        algorithms=[settings.jwt_algorithm],
    )
    return TokenPayload.model_validate(raw)
