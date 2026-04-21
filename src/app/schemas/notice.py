"""Notice API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.notice import NoticeStatus


class NoticeCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=128)
    summary: str | None = Field(default=None, max_length=255)
    content: str = Field(default="")
    cover_url: str | None = Field(default=None, max_length=255)
    publish_at: datetime | None = Field(default=None)
    status: NoticeStatus = Field(default=NoticeStatus.DRAFT)


class NoticeUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=128)
    summary: str | None = Field(default=None, max_length=255)
    content: str | None = Field(default=None)
    cover_url: str | None = Field(default=None, max_length=255)
    publish_at: datetime | None = Field(default=None)
    status: NoticeStatus | None = Field(default=None)


class NoticeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    summary: str | None
    content: str
    cover_url: str | None
    author_user_id: int | None
    publish_at: datetime | None
    status: NoticeStatus
    view_count: int
    created_at: datetime
    updated_at: datetime


class NoticeListResponse(BaseModel):
    items: list[NoticeOut]
    total: int
    offset: int
    limit: int
