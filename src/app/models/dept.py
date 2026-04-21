"""部门表 ORM 映射。

树形组织架构：顶级部门 parent_id = NULL；子部门 parent_id 指向父部门。
每个部门通过 `leader_user_id` 可选关联一个负责人用户（soft link，不强约束）。
"""

from enum import IntEnum

from sqlalchemy import BigInteger
from sqlmodel import Field

from app.models.base import AuditedModel


class DeptStatus(IntEnum):
    """部门状态枚举。"""

    DISABLED = 0  # 禁用（停撤销）
    ACTIVE = 1  # 启用


class Dept(AuditedModel, table=True):
    """部门。

    - `code` 稳定标识（英文），便于跨系统打通；
    - `name` 显示名（中文）；
    - 删除前应先把下属用户移出 / 子部门移走（业务层强制）。
    """

    __tablename__ = "depts"

    parent_id: int | None = Field(
        default=None,
        foreign_key="depts.id",
        sa_type=BigInteger,
        index=True,
        description="父部门 ID；根节点为 NULL",
    )
    code: str = Field(
        min_length=1,
        max_length=64,
        unique=True,
        index=True,
        description="部门标识；英文小写+下划线+数字",
    )
    name: str = Field(
        min_length=1,
        max_length=64,
        description="部门显示名",
    )
    leader_user_id: int | None = Field(
        default=None,
        foreign_key="users.id",
        sa_type=BigInteger,
        index=True,
        description="部门负责人 user_id；可为空",
    )
    phone: str | None = Field(
        default=None,
        max_length=20,
        description="部门联系电话",
    )
    email: str | None = Field(
        default=None,
        max_length=128,
        description="部门联系邮箱",
    )
    sort_order: int = Field(default=0, description="同级排序；小数字靠前")
    status: DeptStatus = Field(
        default=DeptStatus.ACTIVE,
        index=True,
        description="部门状态：0=禁用 / 1=启用",
    )
