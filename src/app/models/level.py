"""职级表 ORM 映射。

职级 = 职业等级 / 薪资档位，如 "P5" / "P6"。平表结构。
与岗位独立；一个岗位可跨多个职级（资深 vs 高级工程师）。
"""

from enum import IntEnum

from sqlmodel import Field

from app.models.base import AuditedModel


class LevelStatus(IntEnum):
    """职级状态枚举。"""

    DISABLED = 0
    ACTIVE = 1


class Level(AuditedModel, table=True):
    """职级表。"""

    __tablename__ = "levels"

    code: str = Field(
        min_length=1,
        max_length=64,
        unique=True,
        index=True,
        description="职级标识；如 P5 / M2",
    )
    name: str = Field(min_length=1, max_length=64, description="职级显示名")
    description: str | None = Field(
        default=None,
        max_length=255,
        description="职级说明（能力要求等）",
    )
    sort_order: int = Field(default=0, description="排序权重；越大代表越高级别")
    status: LevelStatus = Field(
        default=LevelStatus.ACTIVE,
        index=True,
        description="状态：0=禁用 / 1=启用",
    )
