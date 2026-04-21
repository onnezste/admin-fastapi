"""MemberLevel API 入参 / 出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.member_level import MemberLevelStatus


class MemberLevelCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(
        min_length=1,
        max_length=32,
        pattern=r"^[a-z0-9][a-z0-9_\-]*$",
    )
    name: str = Field(min_length=1, max_length=32)
    description: str | None = Field(default=None, max_length=255)
    min_points: int = Field(default=0, ge=0)
    discount_rate: int = Field(default=1000, ge=0, le=1000)
    benefits: str | None = Field(default=None, max_length=1024)
    sort_order: int = Field(default=0)
    status: MemberLevelStatus = Field(default=MemberLevelStatus.ACTIVE)


class MemberLevelUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=32)
    description: str | None = Field(default=None, max_length=255)
    min_points: int | None = Field(default=None, ge=0)
    discount_rate: int | None = Field(default=None, ge=0, le=1000)
    benefits: str | None = Field(default=None, max_length=1024)
    sort_order: int | None = Field(default=None)
    status: MemberLevelStatus | None = Field(default=None)


class MemberLevelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str | None
    min_points: int
    discount_rate: int
    benefits: str | None
    sort_order: int
    status: MemberLevelStatus
    created_at: datetime
    updated_at: datetime


class MemberLevelListResponse(BaseModel):
    items: list[MemberLevelOut]
    total: int
    offset: int
    limit: int
