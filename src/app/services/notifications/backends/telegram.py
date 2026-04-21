"""Telegram Bot 后端：https://core.telegram.org/bots/api#sendmessage

config schema:
    {
        "bot_token": "123456:ABC-DEF...",
        "chat_id": "-1001234567890"   // group / channel / user id
    }

payload.to 可以传具体 chat_id 覆盖 config 默认值（多人通知场景有用）。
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
    bot_token = config.get("bot_token")
    default_chat = config.get("chat_id")
    if not bot_token:
        raise ChannelConfigError("telegram", "缺少 bot_token")
    chat_id = payload.to or default_chat
    if not chat_id:
        raise ChannelConfigError("telegram", "缺少 chat_id（config 或 payload.to）")

    text = payload.body_text or _strip_html(payload.body_html or "")
    message = f"*{_md_escape(payload.subject)}*\n\n{text}" if payload.subject else text

    api = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    async with httpx.AsyncClient(timeout=10.0) as c:
        resp = await c.post(
            api,
            json={
                "chat_id": chat_id,
                "text": message,
                "parse_mode": "MarkdownV2",
                "disable_web_page_preview": True,
            },
        )
    if resp.status_code >= 400:
        raise NotificationError(f"Telegram API 拒绝（{resp.status_code}）：{resp.text[:200]}")
    data = resp.json()
    if not data.get("ok"):
        raise NotificationError(f"Telegram 失败：{data.get('description')}")
    return NotificationResult(
        ok=True,
        channel_code="",
        channel_type=ntype.value,
        provider_ref=str((data.get("result") or {}).get("message_id")),
        detail="sent via Telegram",
    )


def _strip_html(html: str) -> str:
    import re  # noqa: PLC0415

    return re.sub(r"<[^>]+>", "", html)


def _md_escape(text: str) -> str:
    """Telegram MarkdownV2 对这些字符要求转义。"""
    specials = r"_*[]()~`>#+-=|{}.!\\"
    return "".join("\\" + ch if ch in specials else ch for ch in text)
