"""SMTP 邮件后端：通用 SMTP（企业邮 / Gmail / 阿里云邮箱 等）。

config schema:
    {
        "host": "smtp.example.com",
        "port": 465,
        "username": "noreply@example.com",
        "password": "<app password>",
        "from_addr": "noreply@example.com",
        "from_name": "Admin 系统",
        "use_ssl": true
    }
"""

from __future__ import annotations

from email.message import EmailMessage
from typing import Any

import aiosmtplib

from app.models.notification_channel import NotificationType
from app.services.notifications.base import (
    ChannelConfigError,
    NotificationPayload,
    NotificationResult,
)


def _require(config: dict[str, Any], key: str, code: str = "") -> Any:
    val = config.get(key)
    if val in (None, ""):
        raise ChannelConfigError(code or "email_smtp", f"缺少 {key}")
    return val


async def send(
    payload: NotificationPayload,
    config: dict[str, Any],
    ntype: NotificationType,
) -> NotificationResult:
    to_addr = payload.to
    if not to_addr:
        raise ChannelConfigError("email_smtp", "payload.to 必填")

    host = _require(config, "host")
    port = int(config.get("port") or 465)
    username = config.get("username") or None
    password = config.get("password") or None
    from_addr = _require(config, "from_addr")
    from_name = config.get("from_name") or ""
    use_ssl = bool(config.get("use_ssl", True))

    msg = EmailMessage()
    msg["From"] = f'"{from_name}" <{from_addr}>' if from_name else from_addr
    msg["To"] = to_addr
    msg["Subject"] = payload.subject

    body_text = payload.body_text or _strip_html(payload.body_html or "")
    msg.set_content(body_text)
    if payload.body_html:
        msg.add_alternative(payload.body_html, subtype="html")

    await aiosmtplib.send(
        msg,
        hostname=host,
        port=port,
        username=username,
        password=password,
        use_tls=use_ssl,
    )
    return NotificationResult(
        ok=True,
        channel_code="",
        channel_type=ntype.value,
        detail="sent via SMTP",
    )


def _strip_html(html: str) -> str:
    import re  # noqa: PLC0415 - 仅 fallback 用

    return re.sub(r"<[^>]+>", "", html)
