"""通知服务：DB 驱动的多通道（Email / Telegram / WhatsApp / Webhook）。

对外 API：
- `send(session, code, payload)` —— 同步发送（用于测试 / 少量即发）
- `await send_notification.kiq(code, payload_dict)` —— Taskiq 异步入队
- `invalidate(code)` —— 写完通道配置主动清缓存

设计要点：
- 配置全部落 `notification_channels` 表，JSONB 存各后端的 secrets 等；
- 查询走 Redis 缓存（60s TTL，`notif:channel:{code}`），改完主动 invalidate；
- 每类后端 `notify.<type>` feature flag 做"类型级开关"，compliance 场景一关到底；
- 路由 / 任务层不需要知道后端类型；换 Resend 只改 DB 不改代码。
"""

from app.services.notifications.base import (
    ChannelConfigError,
    ChannelNotFoundError,
    ChannelTypeDisabledError,
    NotificationError,
    NotificationPayload,
    NotificationResult,
)
from app.services.notifications.dispatcher import (
    channel_enabled,
    invalidate,
    send,
)

__all__ = [
    "ChannelConfigError",
    "ChannelNotFoundError",
    "ChannelTypeDisabledError",
    "NotificationError",
    "NotificationPayload",
    "NotificationResult",
    "channel_enabled",
    "invalidate",
    "send",
]
