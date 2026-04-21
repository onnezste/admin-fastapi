"""OAuth 第三方登录 service 包。

对外暴露：
- `get_provider(name)` → 根据 provider 标识取 Provider 实例
- `login_or_link(session, provider, profile, ip)` → 统一"绑旧账号 / 建新会员"逻辑

新增 provider 步骤：
1. 在 models.member_oauth_identity.OAuthProvider 加枚举值
2. 在 providers/ 下新建 XxxProvider(base.OAuthProvider)
3. 在 get_provider() 工厂里注册
"""

from app.services.oauth.base import ExternalProfile, OAuthProvider
from app.services.oauth.providers import get_provider
from app.services.oauth.service import login_or_link

__all__ = ["ExternalProfile", "OAuthProvider", "get_provider", "login_or_link"]
