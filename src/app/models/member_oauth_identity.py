"""C 端会员的第三方身份绑定表。

一个 member 可以绑定多个 provider（微信 / GitHub / Google），
一个 (provider, external_id) 只绑一个 member（即"这个微信号只属于一个会员"）。
"""

from enum import StrEnum

from sqlalchemy import BigInteger, UniqueConstraint
from sqlmodel import Field

from app.models.base import AuditedModel


class OAuthProvider(StrEnum):
    """支持的 OAuth 第三方。添加新 provider 时同步更新服务层适配器。"""

    GITHUB = "github"
    WECHAT = "wechat"
    GOOGLE = "google"


class MemberOAuthIdentity(AuditedModel, table=True):
    """会员与第三方账号的绑定关系。"""

    __tablename__ = "member_oauth_identities"
    __table_args__ = (
        # (provider, external_id) 全局唯一，防止同一第三方账号被绑到多个会员
        UniqueConstraint("provider", "external_id", name="uq_oauth_provider_externalid"),
    )

    member_id: int = Field(
        foreign_key="members.id",
        sa_type=BigInteger,
        index=True,
        description="本地会员 ID",
    )
    provider: OAuthProvider = Field(
        index=True,
        description="第三方平台类型",
    )
    external_id: str = Field(
        max_length=128,
        index=True,
        description="第三方唯一 ID（如微信 unionid / GitHub login / Google sub）",
    )
    external_username: str | None = Field(
        default=None,
        max_length=128,
        description="第三方用户名快照（方便在后台管理页显示）",
    )
    external_email: str | None = Field(
        default=None,
        max_length=128,
        description="第三方邮箱（可用于引流同邮箱账号合并）",
    )
    avatar_url: str | None = Field(
        default=None,
        max_length=255,
        description="第三方头像 URL 快照",
    )
