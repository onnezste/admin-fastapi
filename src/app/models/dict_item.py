"""数据字典条目表 ORM 映射。

每个 DictType 下挂 0-N 个 DictItem。key 在同一类型内唯一（通过联合索引保证），
业务代码按 (type.code, item.key) 两段式查找。
"""

from enum import IntEnum

from sqlalchemy import BigInteger, UniqueConstraint
from sqlmodel import Field

from app.models.base import AuditedModel


class DictItemStatus(IntEnum):
    """字典条目状态。"""

    DISABLED = 0
    ACTIVE = 1


class DictItem(AuditedModel, table=True):
    """字典条目。"""

    __tablename__ = "dict_items"
    __table_args__ = (
        # 同一类型下 key 唯一
        UniqueConstraint("type_id", "key", name="uq_dict_items_type_key"),
    )

    type_id: int = Field(
        foreign_key="dict_types.id",
        sa_type=BigInteger,
        index=True,
        description="所属字典类型 ID",
    )
    key: str = Field(
        min_length=1,
        max_length=64,
        description="条目键；如 paid / pending；同类型内唯一",
    )
    label: str = Field(
        min_length=1,
        max_length=64,
        description="条目显示名；如 已付款 / 待付款",
    )
    description: str | None = Field(default=None, max_length=255)
    sort_order: int = Field(default=0, description="同类型内排序")
    status: DictItemStatus = Field(
        default=DictItemStatus.ACTIVE,
        index=True,
        description="状态：0=禁用 / 1=启用",
    )
