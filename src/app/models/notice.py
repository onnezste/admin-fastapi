"""公告表 ORM 映射。

简化模型：标题 + Markdown 正文 + 发布状态 + 发布时间。
更复杂的版本（封面图 / 分类 / 推送渠道）等扩展留给后续业务迭代。
"""

from datetime import datetime
from enum import IntEnum

from sqlalchemy import BigInteger, DateTime, Text
from sqlmodel import Field

from app.models.base import AuditedModel


class NoticeStatus(IntEnum):
    """公告状态。"""

    DRAFT = 0  # 草稿（未发布）
    PUBLISHED = 1  # 已发布
    ARCHIVED = 2  # 归档（不再显示，但保留历史）


class Notice(AuditedModel, table=True):
    """公告 / 通知。"""

    __tablename__ = "notices"

    title: str = Field(
        min_length=1,
        max_length=128,
        description="公告标题",
    )
    summary: str | None = Field(
        default=None,
        max_length=255,
        description="摘要；列表页展示；为空则截取正文",
    )
    content: str = Field(
        default="",
        sa_type=Text,
        description="公告正文，Markdown 或 HTML 片段",
    )
    cover_url: str | None = Field(
        default=None,
        max_length=255,
        description="封面图 URL",
    )
    author_user_id: int | None = Field(
        default=None,
        foreign_key="users.id",
        sa_type=BigInteger,
        index=True,
        description="作者 user_id；可空以支持系统自动公告",
    )
    publish_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="计划发布时间（UTC）；用于定时发布",
    )
    status: NoticeStatus = Field(
        default=NoticeStatus.DRAFT,
        index=True,
        description="状态：0=草稿 / 1=已发布 / 2=归档",
    )
    view_count: int = Field(
        default=0,
        description="浏览次数计数器",
    )
