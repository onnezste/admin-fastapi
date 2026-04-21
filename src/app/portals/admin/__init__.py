"""Admin 后台 SSR 子包。

路由装配：每个 views/*.py 导出 router，这里聚合为 `admin_router`。
"""

from fastapi import APIRouter

from app.portals.admin.views import (
    account,
    audit_logs,
    auth,
    configs,
    dashboard,
    depts,
    dicts,
    feature_flags,
    levels,
    member_levels,
    members,
    menus,
    messages,
    notices,
    notification_channels,
    positions,
    roles,
    users,
)

admin_router = APIRouter(prefix="/admin", tags=["admin-portal"])
admin_router.include_router(auth.router)
admin_router.include_router(dashboard.router)
admin_router.include_router(users.router)
admin_router.include_router(roles.router)
admin_router.include_router(menus.router)
admin_router.include_router(depts.router)
admin_router.include_router(positions.router)
admin_router.include_router(levels.router)
admin_router.include_router(dicts.router)
admin_router.include_router(configs.router)
admin_router.include_router(notices.router)
admin_router.include_router(members.router)
admin_router.include_router(member_levels.router)
admin_router.include_router(feature_flags.router)
admin_router.include_router(notification_channels.router)
admin_router.include_router(messages.router)
admin_router.include_router(audit_logs.router)
admin_router.include_router(account.router)

__all__ = ["admin_router"]
