"""邮件模板渲染：独立的 Jinja env，把 subject / html / text 分别 render。

模板位置：`templates/emails/<name>.html` 与 `<name>.subject.txt`，可选 `<name>.text.txt`。

为什么独立 env：
- 邮件模板不需要 request / 登录态 / i18n context processors，单独 env 更简单
- autoescape 默认开启（HTML 邮件最容易中 XSS，跟做 SSR 页一样对待）
- template 文件夹自己的根，避免和 admin/client 的路径撞

调用方用法：
    from app.services.email_templates import render_email
    subject, html, text = render_email(
        "password_reset_member",
        reset_link="https://...",
        valid_hours=1,
    )
    await send_email.kiq(to=member.email, subject=subject, body_html=html, body_text=text)
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, TemplateNotFound, select_autoescape

_TEMPLATE_DIR = Path(__file__).resolve().parents[3] / "templates" / "emails"

_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


class EmailTemplateError(RuntimeError):
    """模板渲染失败基类。"""


def render_email(template_name: str, **context: object) -> tuple[str, str, str]:
    """渲染一组（subject, html, text）。缺 text 时自动从 html 去标签降级。

    必需文件：
    - `<name>.subject.txt`：一行标题
    - `<name>.html`：HTML 正文，可继承 `_base.html`

    可选文件：
    - `<name>.text.txt`：纯文本正文（供不渲染 HTML 的客户端）。没有则 html 去标签。
    """
    try:
        subject = _env.get_template(f"{template_name}.subject.txt").render(**context).strip()
        html = _env.get_template(f"{template_name}.html").render(**context)
    except TemplateNotFound as exc:
        raise EmailTemplateError(f"邮件模板不存在：{exc.name}") from exc

    try:
        text = _env.get_template(f"{template_name}.text.txt").render(**context).strip()
    except TemplateNotFound:
        text = _strip_tags(html)
    return subject, html, text


def _strip_tags(html: str) -> str:
    """HTML → 纯文本兜底；不追求完美。"""
    import re  # noqa: PLC0415

    stripped = re.sub(r"<[^>]+>", "", html)
    # 压缩多空行
    return re.sub(r"\n{3,}", "\n\n", stripped).strip()
