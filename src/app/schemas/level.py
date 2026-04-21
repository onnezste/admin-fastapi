"""Level API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.level import LevelStatus


class LevelCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-zA-Z][a-zA-Z0-9_\-]*$",
        description="职级标识；如 P5 / M2（允许大写以匹配常见命名）",
    )
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int = Field(default=0)
    status: LevelStatus = Field(default=LevelStatus.ACTIVE)


class LevelUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int | None = Field(default=None)
    status: LevelStatus | None = Field(default=None)


class LevelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str | None
    sort_order: int
    status: LevelStatus
    created_at: datetime
    updated_at: datetime


class LevelListResponse(BaseModel):
    items: list[LevelOut]
    total: int
    offset: int
    limit: int
