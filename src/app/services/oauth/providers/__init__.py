"""OAuth provider 实现的工厂。"""

from __future__ import annotations

from app.core.config import get_settings
from app.models.member_oauth_identity import OAuthProvider as OAuthProviderEnum
from app.services.oauth.base import OAuthProvider
from app.services.oauth.providers.github import GitHubProvider
from app.services.oauth.providers.wechat import WeChatProvider


class OAuthNotConfiguredError(RuntimeError):
    def __init__(self, name: str) -> None:
        super().__init__(f"OAuth provider {name!r} 未配置 client_id / client_secret")


def get_provider(name: str | OAuthProviderEnum) -> OAuthProvider:
    """按 provider 名取适配器；配置缺失抛 OAuthNotConfiguredError。"""
    code = name.value if isinstance(name, OAuthProviderEnum) else name
    settings = get_settings()
    if code == OAuthProviderEnum.GITHUB.value:
        if not settings.oauth_github_client_id:
            raise OAuthNotConfiguredError(code)
        return GitHubProvider(
            client_id=settings.oauth_github_client_id,
            client_secret=settings.oauth_github_client_secret.get_secret_value(),
        )
    if code == OAuthProviderEnum.WECHAT.value:
        if not settings.oauth_wechat_app_id:
            raise OAuthNotConfiguredError(code)
        return WeChatProvider(
            app_id=settings.oauth_wechat_app_id,
            app_secret=settings.oauth_wechat_app_secret.get_secret_value(),
        )
    raise OAuthNotConfiguredError(code)
