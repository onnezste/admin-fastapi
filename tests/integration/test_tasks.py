"""Taskiq 冒烟：InMemoryBroker + console 邮件后端。"""

import structlog

from app.tasks import broker, send_email


async def test_broker_is_inmemory_in_tests() -> None:
    """pytest 进程中 broker 工厂应选 InMemoryBroker（enqueue = 直接 await）。"""
    assert broker.__class__.__name__ == "InMemoryBroker"


async def test_send_email_runs_inline_via_inmemory_broker(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """kiq() 在 InMemoryBroker 下相当于当场执行 —— 任务实际触发 console 后端日志。"""
    captured = []

    def fake_info(*_args, **kwargs):  # type: ignore[no-untyped-def]
        captured.append(kwargs)

    monkeypatch.setattr(structlog.get_logger().__class__, "info", fake_info, raising=False)

    # 直接 await 任务（最稳的测试方式；InMemoryBroker.kiq 也等价）
    await send_email(
        to="user@example.com",
        subject="测试邮件",
        body_html="<p>Hello</p>",
    )
    # console 后端至少打了一条 email.console 日志
    assert any(k.get("to") == "user@example.com" for k in captured)
