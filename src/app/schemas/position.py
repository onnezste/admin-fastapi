"""Position API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.position import PositionStatus


class PositionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_\-]*$",
    )
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int = Field(default=0)
    status: PositionStatus = Field(default=PositionStatus.ACTIVE)


class PositionUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int | None = Field(default=None)
    status: PositionStatus | None = Field(default=None)


class PositionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str | None
    sort_order: int
    status: PositionStatus
    created_at: datetime
    updated_at: datetime


class PositionListResponse(BaseModel):
    items: list[PositionOut]
    total: int
    offset: int
    limit: int
