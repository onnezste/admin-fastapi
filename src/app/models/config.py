"""系统配置表 ORM 映射。

简化版：键值存储 + 可选分组。业务代码按 key 查单条。
没引入 value_type（int/bool/json）——v1 一律存字符串，调用方自行解析。
"""

from enum import IntEnum

from sqlmodel import Field

from app.models.base import AuditedModel


class ConfigStatus(IntEnum):
    """配置项状态。"""

    DISABLED = 0
    ACTIVE = 1


class Config(AuditedModel, table=True):
    """系统配置。"""

    __tablename__ = "configs"

    key: str = Field(
        min_length=1,
        max_length=128,
        unique=True,
        index=True,
        description="配置键；如 site.name / upload.max_mb",
    )
    name: str = Field(min_length=1, max_length=64, description="配置显示名")
    value: str = Field(default="", max_length=2000, description="配置值；统一存字符串")
    description: str | None = Field(default=None, max_length=255)
    group_name: str = Field(
        default="default",
        max_length=32,
        index=True,
        description="分组，便于后台分类展示；默认 default",
    )
    sort_order: int = Field(default=0)
    status: ConfigStatus = Field(
        default=ConfigStatus.ACTIVE,
        index=True,
        description="状态：0=禁用 / 1=启用",
    )
