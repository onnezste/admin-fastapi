"""v1 版 JSON API。

路由聚合：每个子模块独立 APIRouter，在此组装成 `v1_router` 供 main.py 挂载。
"""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    auth,
    configs,
    depts,
    dicts,
    levels,
    member_auth,
    member_levels,
    members,
    menus,
    notices,
    positions,
    roles,
    uploads,
    users,
)

v1_router = APIRouter(prefix="/api/v1")
v1_router.include_router(auth.router)
v1_router.include_router(users.router)
v1_router.include_router(roles.router)
v1_router.include_router(menus.router)
v1_router.include_router(depts.router)
v1_router.include_router(positions.router)
v1_router.include_router(levels.router)
v1_router.include_router(dicts.router)
v1_router.include_router(configs.router)
v1_router.include_router(notices.router)
v1_router.include_router(uploads.router)
v1_router.include_router(members.router)
v1_router.include_router(member_levels.router)
v1_router.include_router(member_auth.router)

__all__ = ["v1_router"]
