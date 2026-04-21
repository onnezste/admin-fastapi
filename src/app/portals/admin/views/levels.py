"""职级管理 SSR 视图。"""

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalStr
from app.core.db import get_session
from app.models.level import LevelStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.templates import templates
from app.repositories import level as level_repo
from app.schemas.level import LevelCreate, LevelUpdate
from app.services import level as level_service
from app.services.level import LevelCodeTakenError, LevelNotFoundError

router = APIRouter(
    prefix="/levels",
    dependencies=[Depends(admin_require_perm("system:level"))],
)

OptionalLevelStatus = Annotated[LevelStatus | None, BlankToNone]

_PAGE_SIZE = 20


@router.get("", name="admin.levels.list")
async def list_levels(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalLevelStatus = None,
) -> Response:
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await level_repo.list_paginated(
        session, offset=offset, limit=_PAGE_SIZE, keyword=keyword, status=status_filter
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    return templates.TemplateResponse(
        request,
        "admin/levels/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "status_filter": status_filter,
            "LevelStatus": LevelStatus,
        },
    )


@router.get("/new", name="admin.levels.new")
async def new_form(request: Request, current: AdminUser) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/levels/form.html",
        {
            "current_user": current,
            "mode": "new",
            "level": None,
            "form": {"sort_order": 0, "status": int(LevelStatus.ACTIVE)},
            "error": None,
            "LevelStatus": LevelStatus,
        },
    )


@router.post("/new", name="admin.levels.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Form(min_length=1, max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(LevelStatus.ACTIVE),
) -> Response:
    form_data = {
        "code": code,
        "name": name,
        "description": description,
        "sort_order": sort_order,
        "status": status_value,
    }
    try:
        payload = LevelCreate(
            code=code,
            name=name,
            description=description or None,
            sort_order=sort_order,
            status=LevelStatus(status_value),
        )
        await level_service.create_level(session, payload, operator_id=current.id)
    except (LevelCodeTakenError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "admin/levels/form.html",
            {
                "current_user": current,
                "mode": "new",
                "level": None,
                "form": form_data,
                "error": str(exc),
                "LevelStatus": LevelStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/levels", status_code=302)


@router.get("/{level_id}/edit", name="admin.levels.edit")
async def edit_form(
    level_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    level = await level_repo.get_by_id(session, level_id)
    if level is None:
        return RedirectResponse("/admin/levels", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/levels/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "level": level,
            "form": {
                "code": level.code,
                "name": level.name,
                "description": level.description or "",
                "sort_order": level.sort_order,
                "status": int(level.status),
            },
            "error": None,
            "LevelStatus": LevelStatus,
        },
    )


@router.post("/{level_id}/edit", name="admin.levels.update")
async def update_submit(
    level_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(LevelStatus.ACTIVE),
) -> Response:
    try:
        payload = LevelUpdate(
            name=name,
            description=description or None,
            sort_order=sort_order,
            status=LevelStatus(status_value),
        )
        await level_service.update_level(session, level_id, payload, operator_id=current.id)
    except (LevelNotFoundError, ValueError) as exc:
        level = await level_repo.get_by_id(session, level_id)
        return templates.TemplateResponse(
            request,
            "admin/levels/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "level": level,
                "form": {
                    "code": level.code if level else "",
                    "name": name,
                    "description": description,
                    "sort_order": sort_order,
                    "status": status_value,
                },
                "error": str(exc),
                "LevelStatus": LevelStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/levels", status_code=302)


@router.post("/{level_id}/delete", name="admin.levels.delete")
async def delete_submit(
    level_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    with contextlib.suppress(LevelNotFoundError):
        await level_service.delete_level(session, level_id, operator_id=current.id)
    await session.commit()
    return RedirectResponse("/admin/levels", status_code=302)
