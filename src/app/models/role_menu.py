"""角色-菜单 多对多关联表 ORM 映射。"""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime
from sqlmodel import Field, SQLModel


class RoleMenu(SQLModel, table=True):
    """角色与菜单/权限节点的 N:N 关联表。

    - 复合主键 (role_id, menu_id)；
    - 记录授权时间与操作者，便于追溯"谁给这个角色加上的这个权限"。
    """

    __tablename__ = "role_menus"

    role_id: int = Field(
        foreign_key="roles.id",
        primary_key=True,
        sa_type=BigInteger,
        description="角色 ID",
    )
    menu_id: int = Field(
        foreign_key="menus.id",
        primary_key=True,
        sa_type=BigInteger,
        description="菜单/权限节点 ID",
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
