"""Feature Flag 管理 SSR 视图：列表 + 编辑 + 一键开关。

功能极简（运营多数只需切 enabled / 调灰度百分比）：
- 列表：展示全部 flag + 当前状态 + 快速开关按钮
- 编辑：改 name / description / enabled / rollout_percent
- 开关：POST /admin/feature-flags/{id}/toggle 翻转 enabled

任何写操作后主动 `invalidate(code)` 清 Redis 缓存，本 app 进程内生效；
多进程部署时，60s 内其他进程也会随 TTL 过期自然刷新。
"""

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone
from app.core.db import get_session
from app.models.feature_flag import FeatureFlag
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.services import feature_flag as ff_service

router = APIRouter(
    prefix="/feature-flags",
    dependencies=[Depends(admin_require_perm("system:feature_flag"))],
)

OptionalEnabled = Annotated[bool | None, BlankToNone]


@router.get("", name="admin.feature_flags.list")
async def list_flags(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """列表页：显示所有 flag，按 code 升序。"""
    stmt = select(FeatureFlag).order_by(col(FeatureFlag.code).asc())
    items = list((await session.execute(stmt)).scalars().all())
    return templates.TemplateResponse(
        request,
        "admin/feature_flags/list.html",
        {"current_user": current, "items": items},
    )


@router.post("/{flag_id}/toggle", name="admin.feature_flags.toggle")
async def toggle_flag(
    flag_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """一键翻转 enabled；写入审计。"""
    flag = await session.get(FeatureFlag, flag_id)
    if flag is None:
        return admin_redirect("/admin/feature-flags", error="flag 不存在")
    flag.enabled = not flag.enabled
    flag.updated_by_id = current.id
    session.add(flag)
    await session.commit()
    await ff_service.invalidate(flag.code)
    return RedirectResponse("/admin/feature-flags", status_code=302)


@router.get("/{flag_id}/edit", name="admin.feature_flags.edit")
async def edit_form(
    flag_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    flag = await session.get(FeatureFlag, flag_id)
    if flag is None:
        return RedirectResponse("/admin/feature-flags", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/feature_flags/form.html",
        {
            "current_user": current,
            "flag": flag,
            "error": None,
        },
    )


@router.post("/{flag_id}/edit", name="admin.feature_flags.update")
async def update_submit(
    flag_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    enabled: Annotated[str, Form()] = "",
    rollout_percent: Annotated[int, Form(ge=0, le=100)] = 100,
) -> Response:
    flag = await session.get(FeatureFlag, flag_id)
    if flag is None:
        return RedirectResponse("/admin/feature-flags", status_code=302)
    flag.name = name
    flag.description = description or None
    flag.enabled = enabled == "on"
    flag.rollout_percent = rollout_percent
    flag.updated_by_id = current.id
    session.add(flag)
    await session.commit()
    with contextlib.suppress(Exception):
        await ff_service.invalidate(flag.code)
    return RedirectResponse("/admin/feature-flags", status_code=302)
