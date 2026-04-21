"""密码重置一次性 token 表。

与 JWT 分开存：JWT 自包含+无状态，但密码重置必须"一次性、可吊销"，
所以用 DB 行表示状态：`used_at` 非空 = 已用；`expires_at` 过期 = 失效。
两种账号类型（user / member）共用同一表，通过 `account_type` + `account_id` 区分。
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, DateTime
from sqlmodel import Field

from app.models.base import PKMixin, TimestampMixin


class AccountType(StrEnum):
    """token 归属账号类型。"""

    USER = "user"  # 后台用户 `users` 表
    MEMBER = "member"  # C 端会员 `members` 表


class PasswordResetToken(PKMixin, TimestampMixin, table=True):
    """一次性密码重置 token。

    只存 token 的 hash（与密码同理），即使 DB 泄露攻击者也不能直接用。
    """

    __tablename__ = "password_reset_tokens"

    account_type: AccountType = Field(
        index=True,
        description="归属账号类型：user=后台用户 / member=C 端会员",
    )
    account_id: int = Field(
        sa_type=BigInteger,
        index=True,
        description="对应账号 ID（users.id 或 members.id）",
    )
    token_hash: str = Field(
        max_length=128,
        unique=True,
        index=True,
        description="SHA-256(raw_token) 的 hex；明文 token 只发给用户一次",
    )
    expires_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        index=True,
        description="过期时间（UTC）",
    )
    used_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="使用时间（UTC）；非空代表已兑付，不可再用",
    )
    requested_ip: str | None = Field(
        default=None,
        max_length=45,
        description="请求方 IP，便于审计",
    )
