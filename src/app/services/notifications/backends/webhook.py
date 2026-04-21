"""通用 Webhook 后端：POST 一段 JSON 给任意 URL。

config schema:
    {
        "url": "https://example.com/hook",
        "method": "POST",                  // 可选，默认 POST
        "headers": {"X-Foo": "bar"},       // 可选
        "signing_secret": "xxx"            // 可选：HMAC-SHA256(body, secret) 放 X-Signature
    }

响应体（JSON payload）结构：
    {
        "subject": "...",
        "text": "...",
        "html": "...",
        "to": "...",
        "extra": {...}
    }

签名：若配 signing_secret，会附加 `X-Signature: sha256=<hex>` 头。
"""

from __future__ import annotations

import hashlib
import hmac
import json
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
    url = config.get("url")
    if not url:
        raise ChannelConfigError("webhook", "缺少 url")
    method = (config.get("method") or "POST").upper()
    base_headers = dict(config.get("headers") or {})
    secret = config.get("signing_secret") or ""

    body = {
        "subject": payload.subject,
        "text": payload.body_text,
        "html": payload.body_html,
        "to": payload.to,
        "extra": payload.extra,
    }
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers: dict[str, str] = {"Content-Type": "application/json", **base_headers}
    if secret:
        sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        headers["X-Signature"] = f"sha256={sig}"

    async with httpx.AsyncClient(timeout=10.0) as c:
        resp = await c.request(method, url, content=raw, headers=headers)
    if resp.status_code >= 400:
        raise NotificationError(f"Webhook 远端返 {resp.status_code}：{resp.text[:200]}")
    return NotificationResult(
        ok=True,
        channel_code="",
        channel_type=ntype.value,
        provider_ref=f"http-{resp.status_code}",
        detail=f"posted to {url}",
    )
