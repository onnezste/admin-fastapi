"""岗位管理 SSR 视图。"""

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalStr
from app.core.db import get_session
from app.models.position import PositionStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.templates import templates
from app.repositories import position as position_repo
from app.schemas.position import PositionCreate, PositionUpdate
from app.services import position as position_service
from app.services.position import PositionCodeTakenError, PositionNotFoundError

router = APIRouter(
    prefix="/positions",
    dependencies=[Depends(admin_require_perm("system:position"))],
)

OptionalPositionStatus = Annotated[PositionStatus | None, BlankToNone]

_PAGE_SIZE = 20


@router.get("", name="admin.positions.list")
async def list_positions(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalPositionStatus = None,
) -> Response:
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await position_repo.list_paginated(
        session, offset=offset, limit=_PAGE_SIZE, keyword=keyword, status=status_filter
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    return templates.TemplateResponse(
        request,
        "admin/positions/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "status_filter": status_filter,
            "PositionStatus": PositionStatus,
        },
    )


@router.get("/new", name="admin.positions.new")
async def new_form(request: Request, current: AdminUser) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/positions/form.html",
        {
            "current_user": current,
            "mode": "new",
            "position": None,
            "form": {"sort_order": 0, "status": int(PositionStatus.ACTIVE)},
            "error": None,
            "PositionStatus": PositionStatus,
        },
    )


@router.post("/new", name="admin.positions.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Form(min_length=1, max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(PositionStatus.ACTIVE),
) -> Response:
    form_data = {
        "code": code,
        "name": name,
        "description": description,
        "sort_order": sort_order,
        "status": status_value,
    }
    try:
        payload = PositionCreate(
            code=code,
            name=name,
            description=description or None,
            sort_order=sort_order,
            status=PositionStatus(status_value),
        )
        await position_service.create_position(session, payload, operator_id=current.id)
    except (PositionCodeTakenError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "admin/positions/form.html",
            {
                "current_user": current,
                "mode": "new",
                "position": None,
                "form": form_data,
                "error": str(exc),
                "PositionStatus": PositionStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/positions", status_code=302)


@router.get("/{position_id}/edit", name="admin.positions.edit")
async def edit_form(
    position_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    position = await position_repo.get_by_id(session, position_id)
    if position is None:
        return RedirectResponse("/admin/positions", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/positions/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "position": position,
            "form": {
                "code": position.code,
                "name": position.name,
                "description": position.description or "",
                "sort_order": position.sort_order,
                "status": int(position.status),
            },
            "error": None,
            "PositionStatus": PositionStatus,
        },
    )


@router.post("/{position_id}/edit", name="admin.positions.update")
async def update_submit(
    position_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(PositionStatus.ACTIVE),
) -> Response:
    try:
        payload = PositionUpdate(
            name=name,
            description=description or None,
            sort_order=sort_order,
            status=PositionStatus(status_value),
        )
        await position_service.update_position(
            session, position_id, payload, operator_id=current.id
        )
    except (PositionNotFoundError, ValueError) as exc:
        position = await position_repo.get_by_id(session, position_id)
        return templates.TemplateResponse(
            request,
            "admin/positions/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "position": position,
                "form": {
                    "code": position.code if position else "",
                    "name": name,
                    "description": description,
                    "sort_order": sort_order,
                    "status": status_value,
                },
                "error": str(exc),
                "PositionStatus": PositionStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/positions", status_code=302)


@router.post("/{position_id}/delete", name="admin.positions.delete")
async def delete_submit(
    position_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    with contextlib.suppress(PositionNotFoundError):
        await position_service.delete_position(session, position_id, operator_id=current.id)
    await session.commit()
    return RedirectResponse("/admin/positions", status_code=302)
