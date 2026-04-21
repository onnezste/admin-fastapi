"""用户-角色 多对多关联表 ORM 映射。"""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime
from sqlmodel import Field, SQLModel


class UserRole(SQLModel, table=True):
    """用户与角色的 N:N 关联表。

    - 复合主键 (user_id, role_id)，无代理主键；
    - 记录 `created_at` 与 `created_by_id`，便于审计"这个角色是谁什么时候给他加上的"；
    - 软删：不启用。角色分配是简单的"有/无"关系，要撤销直接删行。
    """

    __tablename__ = "user_roles"

    user_id: int = Field(
        foreign_key="users.id",
        primary_key=True,
        sa_type=BigInteger,
        description="用户 ID",
    )
    role_id: int = Field(
        foreign_key="roles.id",
        primary_key=True,
        sa_type=BigInteger,
        description="角色 ID",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="授权时间（UTC）",
    )
    created_by_id: int | None = Field(
        default=None,
        foreign_key="users.id",
        sa_type=BigInteger,
        description="执行授权的操作者；NULL 表示系统/seed",
    )
