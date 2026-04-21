"""通知 dispatcher + 后端集成测试。

远端 HTTP 调用（Resend / TG / WhatsApp / Webhook）全部用 respx mock；
不真发网络请求。SMTP 后端用 aiosmtplib 的 mock 略重，这里覆盖 dispatcher
层 + JSON-based 后端（Resend / TG / WhatsApp / Webhook）+ 缓存 / FF 逻辑。
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feature_flag import FeatureFlag
from app.models.notification_channel import NotificationChannel, NotificationType
from app.services import feature_flag as ff_service
from app.services.notifications import (
    ChannelNotFoundError,
    NotificationPayload,
    channel_enabled,
    invalidate,
    send,
)
from app.services.notifications.base import ChannelTypeDisabledError


async def _enable_type_flag(session: AsyncSession, code: str) -> None:
    """确保 `notify.<type>` 这个 feature flag 存在且开启。"""
    existing = [
        r
        for r in (
            await session.execute(
                __import__("sqlmodel").select(FeatureFlag).where(FeatureFlag.code == code)
            )
        )
        .scalars()
        .all()
    ]
    if not existing:
        session.add(FeatureFlag(code=code, name=code, enabled=True, rollout_percent=100))
    else:
        existing[0].enabled = True
        existing[0].rollout_percent = 100
        session.add(existing[0])
    await session.commit()
    await ff_service.invalidate(code)


# ---------- dispatcher 通用行为 ----------


async def test_missing_channel_raises(db_session: AsyncSession) -> None:
    with pytest.raises(ChannelNotFoundError):
        await send(db_session, "nope", NotificationPayload(subject="hi"))


async def test_disabled_channel_raises(db_session: AsyncSession) -> None:
    db_session.add(
        NotificationChannel(
            code="disabled_email",
            name="x",
            type=NotificationType.EMAIL_RESEND,
            enabled=False,
            config={"api_key": "re_x", "from_addr": "a@b.com"},
        )
    )
    await db_session.commit()
    await invalidate("disabled_email")
    with pytest.raises(ChannelNotFoundError):
        await send(db_session, "disabled_email", NotificationPayload(subject="hi", to="x@y.com"))


async def test_feature_flag_off_blocks_channel(db_session: AsyncSession) -> None:
    """即便通道 enabled=true，notify.<type> flag 关了也不发。"""
    db_session.add(
        NotificationChannel(
            code="tg_check",
            name="x",
            type=NotificationType.TELEGRAM,
            enabled=True,
            config={"bot_token": "1:x", "chat_id": "123"},
        )
    )
    # 显式关 notify.telegram
    db_session.add(
        FeatureFlag(
            code="notify.telegram",
            name="x",
            enabled=False,
            rollout_percent=100,
        )
    )
    await db_session.commit()
    await invalidate("tg_check")
    await ff_service.invalidate("notify.telegram")
    with pytest.raises(ChannelTypeDisabledError):
        await send(db_session, "tg_check", NotificationPayload(subject="hi"))


async def test_channel_enabled_helper(db_session: AsyncSession) -> None:
    """channel_enabled 复合判断：行 enabled + FF 都开才返 True。"""
    db_session.add(
        NotificationChannel(
            code="wh_on",
            name="x",
            type=NotificationType.WEBHOOK,
            enabled=True,
            config={"url": "https://example.com/hook"},
        )
    )
    await db_session.commit()
    await invalidate("wh_on")
    await _enable_type_flag(db_session, "notify.webhook")
    assert await channel_enabled(db_session, "wh_on") is True


# ---------- 具体后端（HTTP mocked via respx/httpx MockTransport） ----------


async def test_resend_send_success(db_session: AsyncSession) -> None:
    db_session.add(
        NotificationChannel(
            code="resend_test",
            name="resend",
            type=NotificationType.EMAIL_RESEND,
            enabled=True,
            config={"api_key": "re_test", "from_addr": "sender@example.com"},
        )
    )
    await db_session.commit()
    await invalidate("resend_test")
    await _enable_type_flag(db_session, "notify.email_resend")

    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        import json as _json  # noqa: PLC0415

        captured["body"] = _json.loads(request.content)
        return httpx.Response(200, json={"id": "re_mock_123"})

    # patch httpx.AsyncClient to route to our mock transport
    original = httpx.AsyncClient

    class _MockClient(httpx.AsyncClient):
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(**kwargs)

    httpx.AsyncClient = _MockClient  # type: ignore[misc]
    try:
        result = await send(
            db_session,
            "resend_test",
            NotificationPayload(
                subject="Hello",
                body_html="<p>Hi</p>",
                to="user@example.com",
            ),
        )
    finally:
        httpx.AsyncClient = original  # type: ignore[misc]

    assert result.ok
    assert result.provider_ref == "re_mock_123"
    assert captured["auth"] == "Bearer re_test"
    assert captured["body"]["to"] == ["user@example.com"]
    assert captured["body"]["subject"] == "Hello"


async def test_telegram_send_success(db_session: AsyncSession) -> None:
    db_session.add(
        NotificationChannel(
            code="tg_test",
            name="tg",
            type=NotificationType.TELEGRAM,
            enabled=True,
            config={"bot_token": "1:ABC", "chat_id": "-100"},
        )
    )
    await db_session.commit()
    await invalidate("tg_test")
    await _enable_type_flag(db_session, "notify.telegram")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

    original = httpx.AsyncClient

    class _MockClient(httpx.AsyncClient):
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(**kwargs)

    httpx.AsyncClient = _MockClient  # type: ignore[misc]
    try:
        result = await send(
            db_session,
            "tg_test",
            NotificationPayload(subject="Alert", body_text="服务异常"),
        )
    finally:
        httpx.AsyncClient = original  # type: ignore[misc]
    assert result.ok
    assert result.provider_ref == "42"


async def test_webhook_send_with_signature(db_session: AsyncSession) -> None:
    db_session.add(
        NotificationChannel(
            code="wh_test",
            name="wh",
            type=NotificationType.WEBHOOK,
            enabled=True,
            config={
                "url": "https://example.com/hook",
                "signing_secret": "s3cr3t",
            },
        )
    )
    await db_session.commit()
    await invalidate("wh_test")
    await _enable_type_flag(db_session, "notify.webhook")

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["sig"] = request.headers.get("X-Signature")
        captured["body"] = request.content
        return httpx.Response(200, json={"ok": True})

    original = httpx.AsyncClient

    class _MockClient(httpx.AsyncClient):
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(**kwargs)

    httpx.AsyncClient = _MockClient  # type: ignore[misc]
    try:
        result = await send(
            db_session,
            "wh_test",
            NotificationPayload(subject="Hello", body_text="world", extra={"kind": "alert"}),
        )
    finally:
        httpx.AsyncClient = original  # type: ignore[misc]
    assert result.ok
    sig = str(captured["sig"])
    assert sig.startswith("sha256=")
    # 体内含 extra 字段
    body_bytes = captured["body"]
    assert isinstance(body_bytes, bytes)
    assert b'"kind": "alert"' in body_bytes or b'"kind":"alert"' in body_bytes


async def test_whatsapp_send_success(db_session: AsyncSession) -> None:
    db_session.add(
        NotificationChannel(
            code="wa_test",
            name="wa",
            type=NotificationType.WHATSAPP,
            enabled=True,
            config={
                "phone_number_id": "PID",
                "access_token": "TOK",
                "to_number": "8613800000000",
            },
        )
    )
    await db_session.commit()
    await invalidate("wa_test")
    await _enable_type_flag(db_session, "notify.whatsapp")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"messages": [{"id": "wamid.MOCK"}]},
        )

    original = httpx.AsyncClient

    class _MockClient(httpx.AsyncClient):
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(**kwargs)

    httpx.AsyncClient = _MockClient  # type: ignore[misc]
    try:
        result = await send(
            db_session,
            "wa_test",
            NotificationPayload(subject="Hi", body_text="欢迎"),
        )
    finally:
        httpx.AsyncClient = original  # type: ignore[misc]
    assert result.ok
    assert result.provider_ref == "wamid.MOCK"


# ---------- Redis 缓存失效 ----------


async def test_cache_invalidates_on_update(db_session: AsyncSession) -> None:
    """首次 send → 写缓存；修改 config 后 invalidate，下次 send 走新 config。"""
    db_session.add(
        NotificationChannel(
            code="cache_wh",
            name="wh",
            type=NotificationType.WEBHOOK,
            enabled=True,
            config={"url": "https://a.example.com/"},
        )
    )
    await db_session.commit()
    await _enable_type_flag(db_session, "notify.webhook")
    await invalidate("cache_wh")

    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(200)

    original = httpx.AsyncClient

    class _MockClient(httpx.AsyncClient):
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(**kwargs)

    httpx.AsyncClient = _MockClient  # type: ignore[misc]
    try:
        await send(db_session, "cache_wh", NotificationPayload(subject="1"))
        # 改 URL
        import sqlmodel  # noqa: PLC0415

        row = (
            await db_session.execute(
                sqlmodel.select(NotificationChannel).where(NotificationChannel.code == "cache_wh")
            )
        ).scalar_one()
        row.config = {"url": "https://b.example.com/"}
        db_session.add(row)
        await db_session.commit()
        # 不 invalidate —— 应还走老 URL（缓存命中）
        await send(db_session, "cache_wh", NotificationPayload(subject="2"))
        # invalidate 后应该走新 URL
        await invalidate("cache_wh")
        await send(db_session, "cache_wh", NotificationPayload(subject="3"))
    finally:
        httpx.AsyncClient = original  # type: ignore[misc]

    assert seen_urls[0].startswith("https://a.")
    assert seen_urls[1].startswith("https://a.")  # cache 生效
    assert seen_urls[2].startswith("https://b.")
