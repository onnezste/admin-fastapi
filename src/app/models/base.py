"""ORM 基础 mixin：主键 / 时间戳 / 审计 / 软删。

设计要点：
- 所有业务表继承 `AuditedModel`（= PK + 审计 + 软删），字段齐全、语义一致；
- 时间戳一律用 UTC；显示层再按用户时区转换；
- 软删用 `deleted_at` 时间戳而非布尔，保留"谁在何时删的"信息；
- 默认查询**不自动过滤** `deleted_at`；在 repository 层显式加 `where deleted_at IS NULL`，
  避免隐式 WHERE 让开发者看不清 SQL。
"""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    """返回当前 UTC 时间。独立函数便于测试 freeze。"""
    return datetime.now(UTC)


class PKMixin(SQLModel):
    """主键 mixin：统一 BigInteger，避免用户表等 id 超过 int32 范围的隐患。"""

    id: int | None = Field(
        default=None,
        primary_key=True,
        sa_type=BigInteger,
        description="主键 ID（BigInteger 自增）",
    )


class TimestampMixin(SQLModel):
    """时间戳 mixin：记录创建/更新时间，均用 UTC。"""

    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="记录创建时间（UTC）",
    )
    updated_at: datetime = Field(
        default_factory=_utcnow,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        sa_column_kwargs={"onupdate": _utcnow},
        description="记录最后更新时间（UTC，由 SQLAlchemy 自动维护）",
    )


class AuditMixin(TimestampMixin):
    """审计 mixin：在时间戳基础上，记录"谁创建/谁更新"。

    `created_by_id` / `updated_by_id` 允许 NULL，原因：
    - seed 阶段创建的初始超管没有"创建者"；
    - 系统自动任务修改数据时可显式写 NULL。
    """

    created_by_id: int | None = Field(
        default=None,
        foreign_key="users.id",
        sa_type=BigInteger,
        description="创建者用户 ID；NULL 表示系统/未知",
    )
    updated_by_id: int | None = Field(
        default=None,
        foreign_key="users.id",
        sa_type=BigInteger,
        description="最后更新者用户 ID；NULL 表示系统/未知",
    )


class SoftDeleteMixin(SQLModel):
    """软删 mixin：`deleted_at` 非 NULL 表示已删除，保留"何时删的"信息。"""

    deleted_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        index=True,
        description="软删时间戳（UTC）；NULL 表示未删除",
    )

    @property
    def is_deleted(self) -> bool:
        """语义包装，方便业务代码判断。"""
        return self.deleted_at is not None


class AuditedModel(PKMixin, AuditMixin, SoftDeleteMixin):
    """业务表默认基类：主键 + 审计 + 软删 一应俱全。

    具体表继承此类并添加 `table=True` 与业务字段即可。
    """
