"""系统配置 SSR 视图。"""

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalStr
from app.core.db import get_session
from app.models.config import ConfigStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.templates import templates
from app.repositories import config as config_repo
from app.schemas.config import ConfigCreate, ConfigUpdate
from app.services import config as config_service
from app.services.config import ConfigKeyTakenError, ConfigNotFoundError

router = APIRouter(
    prefix="/configs",
    dependencies=[Depends(admin_require_perm("system:config"))],
)

OptionalConfigStatus = Annotated[ConfigStatus | None, BlankToNone]

_PAGE_SIZE = 20


@router.get("", name="admin.configs.list")
async def list_configs(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    group_name: OptionalStr = None,
    status_filter: OptionalConfigStatus = None,
) -> Response:
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await config_repo.list_paginated(
        session,
        offset=offset,
        limit=_PAGE_SIZE,
        keyword=keyword,
        group_name=group_name,
        status=status_filter,
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    return templates.TemplateResponse(
        request,
        "admin/configs/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "group_name": group_name or "",
            "status_filter": status_filter,
            "ConfigStatus": ConfigStatus,
        },
    )


@router.get("/new", name="admin.configs.new")
async def new_form(request: Request, current: AdminUser) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/configs/form.html",
        {
            "current_user": current,
            "mode": "new",
            "config": None,
            "form": {
                "group_name": "default",
                "sort_order": 0,
                "status": int(ConfigStatus.ACTIVE),
            },
            "error": None,
            "ConfigStatus": ConfigStatus,
        },
    )


@router.post("/new", name="admin.configs.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    key: Annotated[str, Form(min_length=1, max_length=128)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    value: Annotated[str, Form(max_length=2000)] = "",
    description: Annotated[str, Form(max_length=255)] = "",
    group_name: Annotated[str, Form(max_length=32)] = "default",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(ConfigStatus.ACTIVE),
) -> Response:
    form_data = {
        "key": key,
        "name": name,
        "value": value,
        "description": description,
        "group_name": group_name,
        "sort_order": sort_order,
        "status": status_value,
    }
    try:
        payload = ConfigCreate(
            key=key,
            name=name,
            value=value,
            description=description or None,
            group_name=group_name,
            sort_order=sort_order,
            status=ConfigStatus(status_value),
        )
        await config_service.create_config(session, payload, operator_id=current.id)
    except (ConfigKeyTakenError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "admin/configs/form.html",
            {
                "current_user": current,
                "mode": "new",
                "config": None,
                "form": form_data,
                "error": str(exc),
                "ConfigStatus": ConfigStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/configs", status_code=302)


@router.get("/{config_id}/edit", name="admin.configs.edit")
async def edit_form(
    config_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    config = await config_repo.get_by_id(session, config_id)
    if config is None:
        return RedirectResponse("/admin/configs", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/configs/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "config": config,
            "form": {
                "key": config.key,
                "name": config.name,
                "value": config.value,
                "description": config.description or "",
                "group_name": config.group_name,
                "sort_order": config.sort_order,
                "status": int(config.status),
            },
            "error": None,
            "ConfigStatus": ConfigStatus,
        },
    )


@router.post("/{config_id}/edit", name="admin.configs.update")
async def update_submit(
    config_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    value: Annotated[str, Form(max_length=2000)] = "",
    description: Annotated[str, Form(max_length=255)] = "",
    group_name: Annotated[str, Form(max_length=32)] = "default",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(ConfigStatus.ACTIVE),
) -> Response:
    try:
        payload = ConfigUpdate(
            name=name,
            value=value,
            description=description or None,
            group_name=group_name,
            sort_order=sort_order,
            status=ConfigStatus(status_value),
        )
        await config_service.update_config(session, config_id, payload, operator_id=current.id)
    except (ConfigNotFoundError, ValueError) as exc:
        config = await config_repo.get_by_id(session, config_id)
        return templates.TemplateResponse(
            request,
            "admin/configs/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "config": config,
                "form": {
                    "key": config.key if config else "",
                    "name": name,
                    "value": value,
                    "description": description,
                    "group_name": group_name,
                    "sort_order": sort_order,
                    "status": status_value,
                },
                "error": str(exc),
                "ConfigStatus": ConfigStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/configs", status_code=302)


@router.post("/{config_id}/delete", name="admin.configs.delete")
async def delete_submit(
    config_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    with contextlib.suppress(ConfigNotFoundError):
        await config_service.delete_config(session, config_id, operator_id=current.id)
    await session.commit()
    return RedirectResponse("/admin/configs", status_code=302)
