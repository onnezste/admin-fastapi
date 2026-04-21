"""通知通道表：所有外发消息通道（邮件 / Telegram / WhatsApp / Webhook）的配置存这。

设计原则：
- **配置不写环境变量**：SMTP host、Resend API key、TG bot token 等全部落 DB，
  运营改完即生效，不需要重启 app；
- **按 code 调**：业务代码写 `send("primary_email", ...)`，不关心底下走哪个后端；
- **config 用 JSONB**：不同 type 的配置 schema 不同，扁平表装不下，用 JSONB +
  Pydantic 在服务层做类型校验；
- **Feature Flag 控制类型级开关**：`notify.email` / `notify.telegram` 等 flag 关了
  即使通道自己 enabled=true 也不发 —— 这样"整类关停"一下就能做（合规 / 故障）。
"""

from enum import StrEnum
from typing import Any

from sqlalchemy import JSON
from sqlmodel import Field

from app.models.base import AuditedModel


class NotificationType(StrEnum):
    """通知通道类型枚举。新增一种后端就加一个值。"""

    EMAIL_SMTP = "email_smtp"
    EMAIL_RESEND = "email_resend"
    TELEGRAM = "telegram"
    WHATSAPP = "whatsapp"
    WEBHOOK = "webhook"


class NotificationChannel(AuditedModel, table=True):
    """通知通道配置。"""

    __tablename__ = "notification_channels"

    code: str = Field(
        min_length=1,
        max_length=64,
        unique=True,
        index=True,
        description="通道标识；业务层按 code 调，如 primary_email / ops_telegram",
    )
    name: str = Field(
        min_length=1,
        max_length=64,
        description="运营显示名（中文），在管理页能看到",
    )
    type: NotificationType = Field(
        index=True,
        description="后端实现类型",
    )
    description: str | None = Field(
        default=None,
        max_length=255,
        description="通道用途说明，填给运营看",
    )
    enabled: bool = Field(
        default=False,
        index=True,
        description="启用开关；关闭后 dispatcher 会跳过本通道",
    )
    config: dict[str, Any] = Field(
        default_factory=dict,
        sa_type=JSON,
        description=(
            "通道配置 JSON；按 type 不同 schema 不同："
            "email_smtp: {host, port, username, password, from_addr, from_name, use_ssl}; "
            "email_resend: {api_key, from_addr, from_name}; "
            "telegram: {bot_token, chat_id}; "
            "whatsapp: {phone_number_id, access_token, to_number}; "
            "webhook: {url, method?, headers?, signing_secret?}"
        ),
    )
    sort_order: int = Field(default=0, description="列表排序权重")
