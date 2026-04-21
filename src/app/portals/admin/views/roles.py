"""角色管理 SSR 视图。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalStr
from app.core.db import get_session
from app.models.role import RoleStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.rbac import rebuild_policies_from_db
from app.repositories import menu as menu_repo
from app.repositories import role as role_repo
from app.schemas.role import RoleCreate, RoleUpdate
from app.services import role as role_service
from app.services.menu import build_flat_indented
from app.services.role import (
    ProtectedRoleError,
    RoleCodeTakenError,
    RoleInUseError,
    RoleNotFoundError,
)

router = APIRouter(
    prefix="/roles",
    dependencies=[Depends(admin_require_perm("system:role"))],
)

OptionalRoleStatus = Annotated[RoleStatus | None, BlankToNone]

_PAGE_SIZE = 20


@router.get("", name="admin.roles.list")
async def list_roles(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalRoleStatus = None,
) -> Response:
    """列表页。"""
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await role_repo.list_paginated(
        session,
        offset=offset,
        limit=_PAGE_SIZE,
        keyword=keyword,
        status=status_filter,
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)

    return templates.TemplateResponse(
        request,
        "admin/roles/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "status_filter": status_filter,
            "RoleStatus": RoleStatus,
        },
    )


@router.get("/new", name="admin.roles.new")
async def new_role_form(request: Request, current: AdminUser) -> Response:
    """新建角色表单页。"""
    return templates.TemplateResponse(
        request,
        "admin/roles/form.html",
        {
            "current_user": current,
            "mode": "new",
            "role": None,
            "form": {"sort_order": 0, "status": int(RoleStatus.ACTIVE)},
            "error": None,
            "RoleStatus": RoleStatus,
        },
    )


@router.post("/new", name="admin.roles.create")
async def create_role_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Form(min_length=2, max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(RoleStatus.ACTIVE),
) -> Response:
    """处理新建提交。"""
    form_data = {
        "code": code,
        "name": name,
        "description": description,
        "sort_order": sort_order,
        "status": status_value,
    }
    try:
        payload = RoleCreate(
            code=code,
            name=name,
            description=description or None,
            sort_order=sort_order,
            status=RoleStatus(status_value),
        )
        await role_service.create_role(session, payload, operator_id=current.id)
    except (RoleCodeTakenError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "admin/roles/form.html",
            {
                "current_user": current,
                "mode": "new",
                "role": None,
                "form": form_data,
                "error": str(exc),
                "RoleStatus": RoleStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/roles", status_code=302)


@router.get("/{role_id}/edit", name="admin.roles.edit")
async def edit_role_form(
    role_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """编辑角色表单页。"""
    role = await role_repo.get_by_id(session, role_id)
    if role is None:
        return RedirectResponse("/admin/roles", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/roles/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "role": role,
            "form": {
                "code": role.code,
                "name": role.name,
                "description": role.description or "",
                "sort_order": role.sort_order,
                "status": int(role.status),
            },
            "error": None,
            "RoleStatus": RoleStatus,
        },
    )


@router.post("/{role_id}/edit", name="admin.roles.update")
async def update_role_submit(
    role_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(RoleStatus.ACTIVE),
) -> Response:
    """处理编辑提交。"""
    try:
        payload = RoleUpdate(
            name=name,
            description=description or None,
            sort_order=sort_order,
            status=RoleStatus(status_value),
        )
        await role_service.update_role(session, role_id, payload, operator_id=current.id)
    except (RoleNotFoundError, ValueError) as exc:
        role = await role_repo.get_by_id(session, role_id)
        return templates.TemplateResponse(
            request,
            "admin/roles/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "role": role,
                "form": {
                    "code": role.code if role else "",
                    "name": name,
                    "description": description,
                    "sort_order": sort_order,
                    "status": status_value,
                },
                "error": str(exc),
                "RoleStatus": RoleStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/roles", status_code=302)


@router.post("/{role_id}/delete", name="admin.roles.delete")
async def delete_role_submit(
    role_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """软删角色；系统保留或有成员的角色会被拒绝。"""
    try:
        await role_service.delete_role(session, role_id, operator_id=current.id)
    except RoleNotFoundError:
        return RedirectResponse("/admin/roles", status_code=302)
    except (ProtectedRoleError, RoleInUseError) as exc:
        return admin_redirect("/admin/roles", error=str(exc))
    await session.commit()
    return RedirectResponse("/admin/roles", status_code=302)


# ---------- 角色 → 菜单 授权 ----------


@router.get("/{role_id}/menus", name="admin.roles.menus")
async def role_menus_form(
    role_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """授权表单：全量菜单树 + 已选集合，勾选框控制。"""
    role = await role_repo.get_by_id(session, role_id)
    if role is None:
        return RedirectResponse("/admin/roles", status_code=302)

    all_menus = await menu_repo.list_all(session)
    indented = build_flat_indented(all_menus)
    assigned = await role_service.list_menus_for_role(session, role_id)
    assigned_ids = {m.id for m in assigned}

    return templates.TemplateResponse(
        request,
        "admin/roles/menus.html",
        {
            "current_user": current,
            "role": role,
            "indented_menus": indented,
            "assigned_ids": assigned_ids,
            "error": None,
        },
    )


@router.post("/{role_id}/menus", name="admin.roles.menus_submit")
async def role_menus_submit(
    role_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """接收多选 menu_ids；成功后同步 Casbin。"""
    form = await request.form()
    raw_ids = form.getlist("menu_ids")
    try:
        menu_ids = [int(x) for x in raw_ids if isinstance(x, str)]
    except ValueError:
        menu_ids = []

    try:
        await role_service.assign_menus_to_role(session, role_id, menu_ids, operator_id=current.id)
    except RoleNotFoundError:
        return RedirectResponse("/admin/roles", status_code=302)
    except ValueError as exc:
        return admin_redirect(f"/admin/roles/{role_id}/menus", error=str(exc))
    await session.commit()

    await rebuild_policies_from_db(session)

    return RedirectResponse("/admin/roles", status_code=302)
