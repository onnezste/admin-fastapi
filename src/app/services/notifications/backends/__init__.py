"""通知后端工厂。type -> 适配器函数映射。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.models.notification_channel import NotificationType
from app.services.notifications.backends import (
    email_resend,
    email_smtp,
    telegram,
    webhook,
    whatsapp,
)
from app.services.notifications.base import NotificationPayload, NotificationResult

Handler = Callable[
    [NotificationPayload, dict[str, Any]],
    Awaitable[NotificationResult],
]


def _wrap(
    type_: NotificationType,
    fn: Callable[..., Awaitable[NotificationResult]],
) -> Handler:
    """把后端函数包成统一签名（payload, config） → result。"""

    async def handler(payload: NotificationPayload, config: dict[str, Any]) -> NotificationResult:
        return await fn(payload, config, type_)

    return handler


_HANDLERS: dict[NotificationType, Handler] = {
    NotificationType.EMAIL_SMTP: _wrap(NotificationType.EMAIL_SMTP, email_smtp.send),
    NotificationType.EMAIL_RESEND: _wrap(NotificationType.EMAIL_RESEND, email_resend.send),
    NotificationType.TELEGRAM: _wrap(NotificationType.TELEGRAM, telegram.send),
    NotificationType.WHATSAPP: _wrap(NotificationType.WHATSAPP, whatsapp.send),
    NotificationType.WEBHOOK: _wrap(NotificationType.WEBHOOK, webhook.send),
}


def get_handler(type_: NotificationType) -> Handler:
    """按类型取处理器；不认识的类型抛 KeyError。"""
    return _HANDLERS[type_]
