"""通知服务共用类型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class NotificationError(Exception):
    """通知发送失败基类。子类区分可重试 / 不可重试。"""


class ChannelNotFoundError(NotificationError):
    def __init__(self, code: str) -> None:
        super().__init__(f"通知通道 {code!r} 不存在或已禁用")


class ChannelTypeDisabledError(NotificationError):
    def __init__(self, ntype: str) -> None:
        super().__init__(f"通知类型 {ntype!r} 已被 Feature Flag 整体关闭")


class ChannelConfigError(NotificationError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"通道 {code!r} 配置不完整：{detail}")


@dataclass(frozen=True)
class NotificationPayload:
    """统一载荷；不同后端用到的字段不同，未用到字段会被忽略。

    约定：
    - `subject`：邮件标题；TG / WhatsApp 会拼进正文头；Webhook 放 payload 顶层
    - `body_text`：纯文本正文
    - `body_html`：富文本（仅邮件后端使用）
    - `to`：收件地址 / 用户 ID / 手机号；按后端解释
    - `extra`：任意附加字段（Webhook 透传给远端 JSON）
    """

    subject: str
    body_text: str | None = None
    body_html: str | None = None
    to: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """供 Taskiq 序列化，dataclass frozen 没有 __getstate__ 那套。"""
        return {
            "subject": self.subject,
            "body_text": self.body_text,
            "body_html": self.body_html,
            "to": self.to,
            "extra": dict(self.extra),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> NotificationPayload:
        return cls(
            subject=d["subject"],
            body_text=d.get("body_text"),
            body_html=d.get("body_html"),
            to=d.get("to"),
            extra=dict(d.get("extra") or {}),
        )


@dataclass(frozen=True)
class NotificationResult:
    """投递结果；各后端用到的字段可能不同。"""

    ok: bool
    channel_code: str
    channel_type: str
    detail: str | None = None
    provider_ref: str | None = None  # 服务商返回的消息 id / message_id 等
