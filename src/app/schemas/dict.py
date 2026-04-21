"""数据字典 API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.dict_item import DictItemStatus
from app.models.dict_type import DictTypeStatus

# ---------- DictType ----------


class DictTypeCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_\-]*$",
        description="类型标识；英文",
    )
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int = Field(default=0)
    status: DictTypeStatus = Field(default=DictTypeStatus.ACTIVE)


class DictTypeUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int | None = Field(default=None)
    status: DictTypeStatus | None = Field(default=None)


class DictTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str | None
    sort_order: int
    status: DictTypeStatus
    created_at: datetime
    updated_at: datetime


class DictTypeListResponse(BaseModel):
    items: list[DictTypeOut]
    total: int
    offset: int
    limit: int


# ---------- DictItem ----------


class DictItemCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    type_id: int = Field(description="所属字典类型 ID")
    key: str = Field(
        min_length=1,
        max_length=64,
        description="条目键；同类型内唯一",
    )
    label: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int = Field(default=0)
    status: DictItemStatus = Field(default=DictItemStatus.ACTIVE)


class DictItemUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    label: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int | None = Field(default=None)
    status: DictItemStatus | None = Field(default=None)


class DictItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type_id: int
    key: str
    label: str
    description: str | None
    sort_order: int
    status: DictItemStatus
    created_at: datetime
    updated_at: datetime
