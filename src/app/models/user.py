"""用户表 ORM 映射。"""

from datetime import datetime
from enum import IntEnum

from sqlalchemy import BigInteger, DateTime
from sqlmodel import Field

from app.models.base import AuditedModel


class UserStatus(IntEnum):
    """用户状态枚举。存 int 便于 DB 索引与排序。"""

    DISABLED = 0  # 禁用（管理员停用）
    ACTIVE = 1  # 启用（正常）
    LOCKED = 2  # 锁定（连续输错密码或安全事件）


class User(AuditedModel, table=True):
    """用户表。

    - `username` 为登录唯一标识，不可改（避免打乱审计轨迹）；
    - `password_hash` 存 argon2id 结果，永远不回存原文；
    - `password_changed_at` 用于强制改密策略（如 90 天轮换）；
    - 关联：`user_roles` → Role（多对多，通过 UserRole 关联表）。
    """

    __tablename__ = "users"

    username: str = Field(
        min_length=3,
        max_length=32,
        unique=True,
        index=True,
        description="登录用户名；3-32 字符；创建后不可修改",
    )
    password_hash: str = Field(
        max_length=255,
        description="argon2id 哈希后的密码；原文永不落库",
    )
    email: str | None = Field(
        default=None,
        max_length=128,
        index=True,
        description="邮箱；可选；用于找回密码与通知",
    )
    phone: str | None = Field(
        default=None,
        max_length=20,
        index=True,
        description="手机号；可选；支持国际格式",
    )
    real_name: str | None = Field(
        default=None,
        max_length=64,
        description="真实姓名；可选",
    )
    nickname: str | None = Field(
        default=None,
        max_length=64,
        description="昵称；用于前端展示",
    )
    avatar_url: str | None = Field(
        default=None,
        max_length=255,
        description="头像 URL；可外链或本地相对路径",
    )
    status: UserStatus = Field(
        default=UserStatus.ACTIVE,
        index=True,
        description="用户状态：0=禁用 / 1=启用 / 2=锁定",
    )
    last_login_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="最近一次登录时间（UTC）",
    )
    last_login_ip: str | None = Field(
        default=None,
        max_length=45,  # 兼容 IPv6 最长文本表示
        description="最近一次登录 IP；IPv4 或 IPv6 文本",
    )
    password_changed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="密码最后修改时间；用于强制轮换策略",
    )
    # ---- 组织架构关联（皆可空，软连接，不级联删） ----
    dept_id: int | None = Field(
        default=None,
        foreign_key="depts.id",
        sa_type=BigInteger,
        index=True,
        description="所属部门 ID；可空，未指派时为 NULL",
    )
    position_id: int | None = Field(
        default=None,
        foreign_key="positions.id",
        sa_type=BigInteger,
        index=True,
        description="岗位 ID；可空",
    )
    level_id: int | None = Field(
        default=None,
        foreign_key="levels.id",
        sa_type=BigInteger,
        index=True,
        description="职级 ID；可空",
    )
