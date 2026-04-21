"""站内信表 ORM 映射。

面向 C 端会员：后台下发通知 / 系统事件通知 / 定向提醒。
三类投递：
- 点对点：`recipient_id` 指定单个会员；
- 广播：`recipient_id` 为 NULL + `broadcast=True`（所有活跃会员可读）；
- 分组：未来加 `group_code` 字段（暂不实现）。

读未读：`read_at` 时间戳；不用布尔，保留"何时读"。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, DateTime, Text
from sqlmodel import Field

from app.models.base import AuditedModel


class MessageLevel(StrEnum):
    """消息级别：用于前端样式 + 过滤。"""

    INFO = "info"  # 普通通知
    SUCCESS = "success"  # 操作成功 / 订单完成 等
    WARNING = "warning"  # 提醒 / 余额不足等
    ERROR = "error"  # 失败 / 风控等


class Message(AuditedModel, table=True):
    """站内信。

    读未读用 `read_at`：NULL = 未读；字段 index 便于按"未读数"查询。
    广播消息不复制到每个收件人，而是由 `MessageRead` 表标记某会员读过某广播。
    """

    __tablename__ = "messages"

    recipient_id: int | None = Field(
        default=None,
        sa_type=BigInteger,
        index=True,
        description="收件人会员 ID；NULL 表示广播",
    )
    broadcast: bool = Field(
        default=False,
        index=True,
        description="是否广播消息；True 时 recipient_id 必为 NULL",
    )
    title: str = Field(
        max_length=128,
        description="消息标题（≤ 128 字符）",
    )
    body: str = Field(
        sa_type=Text,
        description="消息正文（纯文本 / Markdown 均可；渲染层按需处理）",
    )
    level: MessageLevel = Field(
        default=MessageLevel.INFO,
        description="消息级别：info / success / warning / error",
    )
    link_url: str | None = Field(
        default=None,
        max_length=255,
        description="点击跳转 URL；可空",
    )
    read_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        index=True,
        description="读取时间（UTC）；NULL = 未读。广播消息此字段恒为 NULL",
    )


class MessageRead(AuditedModel, table=True):
    """广播消息已读标记：一个 (message_id, member_id) 唯一。"""

    __tablename__ = "message_reads"

    message_id: int = Field(
        foreign_key="messages.id",
        sa_type=BigInteger,
        index=True,
        description="广播消息 ID",
    )
    member_id: int = Field(
        sa_type=BigInteger,
        index=True,
        description="读此广播的会员 ID",
    )
    read_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="读取时间（UTC）",
    )
