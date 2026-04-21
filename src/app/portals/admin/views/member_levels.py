"""会员等级管理 SSR 视图。"""

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalStr
from app.core.db import get_session
from app.models.member_level import MemberLevelStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.repositories import member_level as level_repo
from app.schemas.member_level import MemberLevelCreate, MemberLevelUpdate
from app.services import member_level as level_service
from app.services.member_level import (
    MemberLevelCodeTakenError,
    MemberLevelInUseError,
    MemberLevelNotFoundError,
)

router = APIRouter(
    prefix="/member-levels",
    dependencies=[Depends(admin_require_perm("system:member_level"))],
)

OptionalMemberLevelStatus = Annotated[MemberLevelStatus | None, BlankToNone]

_PAGE_SIZE = 20


@router.get("", name="admin.member_levels.list")
async def list_levels(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalMemberLevelStatus = None,
) -> Response:
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await level_repo.list_paginated(
        session, offset=offset, limit=_PAGE_SIZE, keyword=keyword, status=status_filter
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    return templates.TemplateResponse(
        request,
        "admin/member_levels/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "status_filter": status_filter,
            "MemberLevelStatus": MemberLevelStatus,
        },
    )


@router.get("/new", name="admin.member_levels.new")
async def new_form(request: Request, current: AdminUser) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/member_levels/form.html",
        {
            "current_user": current,
            "mode": "new",
            "level": None,
            "form": {
                "discount_rate": 1000,
                "min_points": 0,
                "sort_order": 0,
                "status": int(MemberLevelStatus.ACTIVE),
            },
            "error": None,
            "MemberLevelStatus": MemberLevelStatus,
        },
    )


@router.post("/new", name="admin.member_levels.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Form(min_length=1, max_length=32)],
    name: Annotated[str, Form(min_length=1, max_length=32)],
    description: Annotated[str, Form(max_length=255)] = "",
    min_points: Annotated[int, Form(ge=0)] = 0,
    discount_rate: Annotated[int, Form(ge=0, le=1000)] = 1000,
    benefits: Annotated[str, Form(max_length=1024)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(MemberLevelStatus.ACTIVE),
) -> Response:
    form_data = {
        "code": code,
        "name": name,
        "description": description,
        "min_points": min_points,
        "discount_rate": discount_rate,
        "benefits": benefits,
        "sort_order": sort_order,
        "status": status_value,
    }
    try:
        payload = MemberLevelCreate(
            code=code,
            name=name,
            description=description or None,
            min_points=min_points,
            discount_rate=discount_rate,
            benefits=benefits or None,
            sort_order=sort_order,
            status=MemberLevelStatus(status_value),
        )
        await level_service.create_level(session, payload, operator_id=current.id)
    except (MemberLevelCodeTakenError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "admin/member_levels/form.html",
            {
                "current_user": current,
                "mode": "new",
                "level": None,
                "form": form_data,
                "error": str(exc),
                "MemberLevelStatus": MemberLevelStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/member-levels", status_code=302)


@router.get("/{level_id}/edit", name="admin.member_levels.edit")
async def edit_form(
    level_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    level = await level_repo.get_by_id(session, level_id)
    if level is None:
        return RedirectResponse("/admin/member-levels", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/member_levels/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "level": level,
            "form": {
                "code": level.code,
                "name": level.name,
                "description": level.description or "",
                "min_points": level.min_points,
                "discount_rate": level.discount_rate,
                "benefits": level.benefits or "",
                "sort_order": level.sort_order,
                "status": int(level.status),
            },
            "error": None,
            "MemberLevelStatus": MemberLevelStatus,
        },
    )


@router.post("/{level_id}/edit", name="admin.member_levels.update")
async def update_submit(
    level_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=32)],
    description: Annotated[str, Form(max_length=255)] = "",
    min_points: Annotated[int, Form(ge=0)] = 0,
    discount_rate: Annotated[int, Form(ge=0, le=1000)] = 1000,
    benefits: Annotated[str, Form(max_length=1024)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(MemberLevelStatus.ACTIVE),
) -> Response:
    try:
        payload = MemberLevelUpdate(
            name=name,
            description=description or None,
            min_points=min_points,
            discount_rate=discount_rate,
            benefits=benefits or None,
            sort_order=sort_order,
            status=MemberLevelStatus(status_value),
        )
        await level_service.update_level(session, level_id, payload, operator_id=current.id)
    except (MemberLevelNotFoundError, ValueError) as exc:
        level = await level_repo.get_by_id(session, level_id)
        return templates.TemplateResponse(
            request,
            "admin/member_levels/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "level": level,
                "form": {
                    "code": level.code if level else "",
                    "name": name,
                    "description": description,
                    "min_points": min_points,
                    "discount_rate": discount_rate,
                    "benefits": benefits,
                    "sort_order": sort_order,
                    "status": status_value,
                },
                "error": str(exc),
                "MemberLevelStatus": MemberLevelStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/member-levels", status_code=302)


@router.post("/{level_id}/delete", name="admin.member_levels.delete")
async def delete_submit(
    level_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    try:
        await level_service.delete_level(session, level_id, operator_id=current.id)
    except MemberLevelInUseError as exc:
        return admin_redirect("/admin/member-levels", error=str(exc))
    except MemberLevelNotFoundError:
        with contextlib.suppress(Exception):
            pass  # 已不存在视为成功
    await session.commit()
    return RedirectResponse("/admin/member-levels", status_code=302)
