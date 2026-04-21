"""Resend 邮件后端：https://resend.com/

config schema:
    {
        "api_key": "re_xxx",
        "from_addr": "noreply@yourdomain.com",
        "from_name": "Admin 系统"   // 可选
    }

Resend POST /emails 接受 JSON body: {from, to, subject, html, text}
返回 {id: "..."}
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

_API_URL = "https://api.resend.com/emails"


async def send(
    payload: NotificationPayload,
    config: dict[str, Any],
    ntype: NotificationType,
) -> NotificationResult:
    if not payload.to:
        raise ChannelConfigError("email_resend", "payload.to 必填")
    api_key = config.get("api_key")
    from_addr = config.get("from_addr")
    if not api_key or not from_addr:
        raise ChannelConfigError("email_resend", "缺少 api_key 或 from_addr")
    from_name = config.get("from_name") or ""
    from_header = f"{from_name} <{from_addr}>" if from_name else from_addr

    body: dict[str, Any] = {
        "from": from_header,
        "to": [payload.to],
        "subject": payload.subject,
    }
    if payload.body_html:
        body["html"] = payload.body_html
    if payload.body_text:
        body["text"] = payload.body_text

    async with httpx.AsyncClient(timeout=10.0) as c:
        resp = await c.post(
            _API_URL,
            json=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
    if resp.status_code >= 400:
        raise NotificationError(f"Resend API 拒绝（{resp.status_code}）：{resp.text[:200]}")
    data = resp.json()
    return NotificationResult(
        ok=True,
        channel_code="",
        channel_type=ntype.value,
        provider_ref=data.get("id"),
        detail="sent via Resend",
    )
