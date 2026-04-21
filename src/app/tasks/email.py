"""邮件发送异步任务。

把"发一封邮件"的耗时 IO 从 request path 里挪走。在服务层调用：
    from app.tasks import send_email
    await send_email.kiq(to="x@y.com", subject="...", body_html="...")

邮件真实投递逻辑在 app/services/email.py；这里只做 Taskiq 装饰和重试策略。
"""

from __future__ import annotations

from app.services.email import deliver_email
from app.tasks.broker import broker


@broker.task(task_name="email.send", retry_on_error=True, max_retries=3)
async def send_email(
    to: str,
    subject: str,
    body_html: str,
    *,
    body_text: str | None = None,
) -> None:
    """异步发一封邮件。

    - 失败自动重试 3 次（broker 装饰器配置）；
    - 任务自身无副作用写 DB；调用方如需记审计/状态，传 meta 过来。
    """
    await deliver_email(to=to, subject=subject, body_html=body_html, body_text=body_text)
