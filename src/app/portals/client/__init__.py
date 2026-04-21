"""C 端 portal：会员面向的 SSR 前台。

与 admin portal 的边界：
- 使用独立 JWT（Cookie 名 `member_access_token`）；
- 独立 deps（未登录时跳到 /login，不是 /admin/login）；
- 独立模板目录 `templates/client/`；
- 与 admin 共享 services 层 / models 层，但不会互相导入 portal 代码。

路由前缀：根路径 `/`（index 走 `/`；登录 `/login`；会员中心 `/me` 等）。
"""

from fastapi import APIRouter

from app.portals.client.views import (
    auth,
    index,
    messages,
    oauth,
    password_reset,
    preferences,
    profile,
)

client_router = APIRouter(tags=["client-portal"])
client_router.include_router(index.router)
client_router.include_router(auth.router)
client_router.include_router(profile.router)
client_router.include_router(preferences.router)
client_router.include_router(password_reset.router)
client_router.include_router(oauth.router)
client_router.include_router(messages.router)

__all__ = ["client_router"]
