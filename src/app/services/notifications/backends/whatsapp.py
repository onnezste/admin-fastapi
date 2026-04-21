"""WhatsApp Cloud API 后端（Meta 官方）。

https://developers.facebook.com/docs/whatsapp/cloud-api

config schema:
    {
        "phone_number_id": "123456789012345",
        "access_token": "EAAB...",
        "to_number": "8613800138000"   // 默认收件手机号（E.164 不带 +）
    }

注意：WhatsApp 要求会话外首条消息必须用 "template"（需要审核）；此处只发
纯文本 body，适合 24h 会话窗口内的回复场景。模板消息需要扩展 config 定义
模板 name/language/components。
"""

from __future__ import annotations

from typing import Any

import httpx

from app.models.notification_channel import NotificationType
from app.services.notifications.base import (
    ChannelConfigError,
    NotificationError,
    NotificationPayload,
    NotificationResult,
)


async def send(
    payload: NotificationPayload,
    config: dict[str, Any],
    ntype: NotificationType,
) -> NotificationResult:
    phone_id = config.get("phone_number_id")
    token = config.get("access_token")
    if not phone_id or not token:
        raise ChannelConfigError("whatsapp", "缺少 phone_number_id 或 access_token")
    to = payload.to or config.get("to_number")
    if not to:
        raise ChannelConfigError("whatsapp", "缺少 to（config.to_number 或 payload.to）")

    body = payload.body_text or _strip_html(payload.body_html or "") or payload.subject
    full = f"{payload.subject}\n\n{body}" if payload.subject and body else (body or payload.subject)

    url = f"https://graph.facebook.com/v20.0/{phone_id}/messages"
    async with httpx.AsyncClient(timeout=10.0) as c:
        resp = await c.post(
            url,
            json={
                "messaging_product": "whatsapp",
                "to": to,
                "type": "text",
                "text": {"body": full},
            },
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
    if resp.status_code >= 400:
        raise NotificationError(f"WhatsApp API 拒绝（{resp.status_code}）：{resp.text[:200]}")
    data = resp.json()
    msg_id = (data.get("messages") or [{}])[0].get("id")
    return NotificationResult(
        ok=True,
        channel_code="",
        channel_type=ntype.value,
        provider_ref=msg_id,
        detail="sent via WhatsApp",
    )


def _strip_html(html: str) -> str:
    import re  # noqa: PLC0415

    return re.sub(r"<[^>]+>", "", html)
