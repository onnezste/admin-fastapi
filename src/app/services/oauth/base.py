"""OAuth provider 抽象基类 + 通用类型。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class ExternalProfile:
    """从 provider 拿回来的用户档案（归一化后）。"""

    external_id: str
    username: str | None = None
    email: str | None = None
    nickname: str | None = None
    avatar_url: str | None = None


class OAuthProvider(ABC):
    """所有 OAuth 适配器的共同契约。"""

    name: str  # 对应 model.OAuthProvider 枚举值
    default_scope: str = ""

    @abstractmethod
    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        """构造跳转到第三方授权页的 URL。"""

    @abstractmethod
    async def exchange_profile(
        self,
        *,
        code: str,
        redirect_uri: str,
    ) -> ExternalProfile:
        """用 code 换 token，再拉 profile；完整封装。"""
