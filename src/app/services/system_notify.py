"""系统事件通知 hooks。

职责：把内部事件（登录 / 注册 / 管理员敏感操作）fan-out 到一组"系统告警"通道——
TG / WhatsApp / Webhook。C 端会员相关通知走站内信，不走这里。

配置：
- 用 `app.core.config.get_settings().system_notify_channels` 指定 codes 列表（逗号分隔）；
- 未配置时本模块所有 hook 静默空转，生产可以逐步启用；
- 每条通道的 enabled/config 仍然走现有 `notification_channels` 表 + Feature Flag 闸。

为什么不走 DB 配置：这些 hook 要全站统一、绝不能被单个管理员在 UI 里误关，
所以故意放环境变量里；要改就重新部署。

用法：
    from app.services import system_notify
    await system_notify.notify_event("admin.login.success", "管理员 admin 登录", extra={...})
"""

from __future__ import annotations

from typing import Any

import structlog

from app.core.config import get_settings
from app.services.notifications.base import NotificationPayload
from app.tasks.notify import send_notification

logger = structlog.get_logger(__name__)


def _channels() -> list[str]:
    """从配置里读一次，空串过滤掉。"""
    raw = get_settings().system_notify_channels or ""
    return [c.strip() for c in raw.split(",") if c.strip()]


async def notify_event(
    event: str,
    message: str,
    *,
    extra: dict[str, Any] | None = None,
) -> None:
    """对所有配置的系统告警通道 enqueue 一条通知；不阻塞调用方。

    - event：事件代码，如 "admin.login.success" / "user.password_changed"；
    - message：人类可读摘要，会作为正文；
    - extra：结构化补充（登录 IP / 用户 ID 等），Webhook 透传，TG/WA 会拼进正文尾。
    """
    codes = _channels()
    if not codes:
        return
    # 组装人类可读正文：TG / WA 显示，Webhook 透传原样字段
    subject = f"[{event}]"
    body_lines = [message]
    if extra:
        for key, value in extra.items():
            body_lines.append(f"- {key}: {value}")
    body_text = "\n".join(body_lines)
    payload = NotificationPayload(
        subject=subject,
        body_text=body_text,
        extra={"event": event, **(extra or {})},
    )
    for code in codes:
        try:
            await send_notification.kiq(channel_code=code, payload_dict=payload.to_dict())
        except Exception as exc:
            logger.warning("system_notify.enqueue_failed", code=code, event=event, error=str(exc))
