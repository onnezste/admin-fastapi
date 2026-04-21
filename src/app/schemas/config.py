"""Config API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.config import ConfigStatus


class ConfigCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    key: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9._\-]*$",
        description="配置键；小写字母开头；点、短横、下划线分层",
    )
    name: str = Field(min_length=1, max_length=64)
    value: str = Field(default="", max_length=2000)
    description: str | None = Field(default=None, max_length=255)
    group_name: str = Field(default="default", max_length=32)
    sort_order: int = Field(default=0)
    status: ConfigStatus = Field(default=ConfigStatus.ACTIVE)


class ConfigUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=64)
    value: str | None = Field(default=None, max_length=2000)
    description: str | None = Field(default=None, max_length=255)
    group_name: str | None = Field(default=None, max_length=32)
    sort_order: int | None = Field(default=None)
    status: ConfigStatus | None = Field(default=None)


class ConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    name: str
    value: str
    description: str | None
    group_name: str
    sort_order: int
    status: ConfigStatus
    created_at: datetime
    updated_at: datetime


class ConfigListResponse(BaseModel):
    items: list[ConfigOut]
    total: int
    offset: int
    limit: int
