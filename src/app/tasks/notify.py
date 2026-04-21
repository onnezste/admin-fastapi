"""通知异步任务：把 notifications.send 挪出 request path。

使用：
    from app.tasks.notify import send_notification
    await send_notification.kiq(channel_code="primary_email", payload_dict=...)

任务里自己开 session —— 任务执行时 request 已走完，没现成 AsyncSession。
"""

from __future__ import annotations

from typing import Any

from app.core.db import get_session_factory
from app.services.notifications import send
from app.services.notifications.base import NotificationPayload
from app.tasks.broker import broker


@broker.task(task_name="notify.send", retry_on_error=True, max_retries=3)
async def send_notification(
    channel_code: str,
    payload_dict: dict[str, Any],
) -> None:
    """按通道 code 投递一条通知；失败由 Taskiq 自动重试。"""
    payload = NotificationPayload.from_dict(payload_dict)
    factory = get_session_factory()
    async with factory() as session:
        await send(session, channel_code, payload)
