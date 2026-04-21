"""角色表 ORM 映射。"""

from enum import IntEnum

from sqlmodel import Field

from app.models.base import AuditedModel


class RoleStatus(IntEnum):
    """角色状态枚举。"""

    DISABLED = 0  # 禁用（临时停用，不影响历史授权）
    ACTIVE = 1  # 启用


class Role(AuditedModel, table=True):
    """角色表。

    - `code` 为稳定标识符（英文，如 "admin" / "editor"），代码中按 code 判权；
    - `name` 为显示名（中文，可随意改）；
    - 扁平 RBAC：角色之间无继承；用户可同时拥有多个角色（UserRole 多对多）。
    """

    __tablename__ = "roles"

    code: str = Field(
        min_length=2,
        max_length=64,
        unique=True,
        index=True,
        description="角色标识；英文小写+下划线；代码按此判权",
    )
    name: str = Field(
        max_length=64,
        description="角色显示名；用于前端展示，可改",
    )
    description: str | None = Field(
        default=None,
        max_length=255,
        description="角色说明；可选",
    )
    status: RoleStatus = Field(
        default=RoleStatus.ACTIVE,
        index=True,
        description="角色状态：0=禁用 / 1=启用",
    )
    sort_order: int = Field(
        default=0,
        description="排序权重；数字越小越靠前",
    )
