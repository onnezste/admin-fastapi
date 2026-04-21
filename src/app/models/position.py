"""岗位表 ORM 映射。

岗位（职位）= 用户在组织中担任的职能，如 "技术总监" / "产品经理"。
平表结构，无层级。用户与岗位的关联（user.position_id）留到将来再建。
"""

from enum import IntEnum

from sqlmodel import Field

from app.models.base import AuditedModel


class PositionStatus(IntEnum):
    """岗位状态枚举。"""

    DISABLED = 0  # 禁用
    ACTIVE = 1  # 启用


class Position(AuditedModel, table=True):
    """岗位表。"""

    __tablename__ = "positions"

    code: str = Field(
        min_length=1,
        max_length=64,
        unique=True,
        index=True,
        description="岗位标识；小写字母开头",
    )
    name: str = Field(min_length=1, max_length=64, description="岗位显示名")
    description: str | None = Field(
        default=None,
        max_length=255,
        description="岗位说明（职责描述）",
    )
    sort_order: int = Field(default=0, description="排序权重")
    status: PositionStatus = Field(
        default=PositionStatus.ACTIVE,
        index=True,
        description="状态：0=禁用 / 1=启用",
    )
