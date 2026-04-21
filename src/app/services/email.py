"""邮件发送服务抽象。

三种后端（通过 `APP_ENV` / `MAIL_BACKEND` 切换，或直接用 settings 的值）：
- `console`：把邮件 dump 到 stdout，dev 默认；无需真实 SMTP；
- `smtp`：用 aiosmtplib 真投递；生产默认；
- `noop`：完全吞掉，测试用。

调用方不直接调 `deliver_email`，而是 `await send_email.kiq(...)` 走 Taskiq
异步发（见 `app/tasks/email.py`），避免阻塞 request path。
"""

from __future__ import annotations

import re
from email.message import EmailMessage
from typing import Literal

import aiosmtplib
import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)

MailBackend = Literal["console", "smtp", "noop"]


async def deliver_email(
    to: str,
    subject: str,
    body_html: str,
    *,
    body_text: str | None = None,
) -> None:
    """按当前后端发一封邮件；失败抛异常让 Taskiq 重试。"""
    settings = get_settings()
    backend = settings.mail_backend
    if backend == "noop":
        return
    if backend == "console":
        _log_to_console(to, subject, body_html, body_text)
        return
    if backend == "smtp":
        await _deliver_smtp(to, subject, body_html, body_text)
        return
    raise ValueError(f"未知邮件后端: {backend!r}")


def _log_to_console(
    to: str,
    subject: str,
    body_html: str,
    body_text: str | None,
) -> None:
    """把邮件内容写 structlog，方便 dev 直接从日志看到生成的 URL 等。"""
    logger.info(
        "email.console",
        to=to,
        subject=subject,
        # 日志不打 html 主体（太长），只打摘要
        body_text_snippet=(body_text or _strip_tags(body_html))[:500],
    )


def _strip_tags(html: str) -> str:
    """粗暴去标签，只给日志看；不追求严谨。"""
    return re.sub(r"<[^>]+>", "", html)


async def _deliver_smtp(
    to: str,
    subject: str,
    body_html: str,
    body_text: str | None,
) -> None:
    """走 aiosmtplib 真投递。"""
    settings = get_settings()
    msg = EmailMessage()
    msg["From"] = settings.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body_text or _strip_tags(body_html))
    msg.add_alternative(body_html, subtype="html")

    await aiosmtplib.send(
        msg,
        hostname=settings.mail_smtp_host,
        port=settings.mail_smtp_port,
        username=settings.mail_smtp_user or None,
        password=(
            settings.mail_smtp_password.get_secret_value() if settings.mail_smtp_password else None
        ),
        use_tls=settings.mail_smtp_use_ssl,
    )
