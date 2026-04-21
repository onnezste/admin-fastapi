"""数据字典类型表 ORM 映射。

字典类型 = 一组枚举值的分类，例如"订单状态"、"支付方式"。
每个类型下挂 0-N 个 DictItem（具体的可选值）。
"""

from enum import IntEnum

from sqlmodel import Field

from app.models.base import AuditedModel


class DictTypeStatus(IntEnum):
    """字典类型状态。"""

    DISABLED = 0
    ACTIVE = 1


class DictType(AuditedModel, table=True):
    """字典类型。"""

    __tablename__ = "dict_types"

    code: str = Field(
        min_length=1,
        max_length=64,
        unique=True,
        index=True,
        description="字典类型标识；英文；如 order-status",
    )
    name: str = Field(min_length=1, max_length=64, description="类型显示名")
    description: str | None = Field(default=None, max_length=255)
    sort_order: int = Field(default=0, description="排序权重")
    status: DictTypeStatus = Field(
        default=DictTypeStatus.ACTIVE,
        index=True,
        description="状态：0=禁用 / 1=启用",
    )
