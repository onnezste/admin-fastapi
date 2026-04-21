"""菜单管理 SSR 视图。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.core.db import get_session
from app.models.menu import MenuStatus, MenuType
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.repositories import menu as menu_repo
from app.schemas.menu import MenuCreate, MenuUpdate
from app.services import menu as menu_service
from app.services.menu import (
    MenuCodeTakenError,
    MenuCycleError,
    MenuHasChildrenError,
    MenuInUseError,
    MenuNotFoundError,
    MenuParentInvalidError,
    build_flat_indented,
)

router = APIRouter(
    prefix="/menus",
    dependencies=[Depends(admin_require_perm("system:menu"))],
)


@router.get("", name="admin.menus.list")
async def list_menus(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """树形缩进列表；一次性拉全量，前端不分页（菜单数量级小）。"""
    menus = await menu_repo.list_all(session)
    indented = build_flat_indented(menus)
    return templates.TemplateResponse(
        request,
        "admin/menus/list.html",
        {
            "current_user": current,
            "items": indented,  # list of (menu, depth)
            "MenuType": MenuType,
            "MenuStatus": MenuStatus,
        },
    )


@router.get("/new", name="admin.menus.new")
async def new_menu_form(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    parent_id: int | None = None,
) -> Response:
    """新建菜单表单；支持从列表"+"按钮带 parent_id 过来预选父节点。"""
    candidates = await menu_repo.list_for_select(session)
    return templates.TemplateResponse(
        request,
        "admin/menus/form.html",
        {
            "current_user": current,
            "mode": "new",
            "menu": None,
            "form": {
                "parent_id": parent_id,
                "type": int(MenuType.MENU),
                "sort_order": 0,
                "visible": True,
                "status": int(MenuStatus.ACTIVE),
            },
            "parent_candidates": candidates,
            "error": None,
            "MenuType": MenuType,
            "MenuStatus": MenuStatus,
        },
    )


def _parent_id_from_form(raw: str) -> int | None:
    """表单 parent_id 字段转换：空串 / '0' → None（根节点），否则整数。"""
    if raw in {"", "0"}:
        return None
    return int(raw)


@router.post("/new", name="admin.menus.create")
async def create_menu_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Form(min_length=1, max_length=128)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    type_value: Annotated[int, Form(alias="type")] = int(MenuType.MENU),
    parent_id: Annotated[str, Form()] = "",
    path: Annotated[str, Form(max_length=255)] = "",
    component: Annotated[str, Form(max_length=255)] = "",
    icon: Annotated[str, Form(max_length=64)] = "",
    sort_order: Annotated[int, Form()] = 0,
    visible: Annotated[str, Form()] = "",
    status_value: Annotated[int, Form(alias="status")] = int(MenuStatus.ACTIVE),
) -> Response:
    parent_pk = _parent_id_from_form(parent_id)
    form_data = {
        "code": code,
        "name": name,
        "type": type_value,
        "parent_id": parent_pk,
        "path": path,
        "component": component,
        "icon": icon,
        "sort_order": sort_order,
        "visible": visible == "on",
        "status": status_value,
    }
    try:
        payload = MenuCreate(
            code=code,
            name=name,
            type=MenuType(type_value),
            parent_id=parent_pk,
            path=path or None,
            component=component or None,
            icon=icon or None,
            sort_order=sort_order,
            visible=visible == "on",
            status=MenuStatus(status_value),
        )
        await menu_service.create_menu(session, payload, operator_id=current.id)
    except (MenuCodeTakenError, MenuParentInvalidError, ValueError) as exc:
        candidates = await menu_repo.list_for_select(session)
        return templates.TemplateResponse(
            request,
            "admin/menus/form.html",
            {
                "current_user": current,
                "mode": "new",
                "menu": None,
                "form": form_data,
                "parent_candidates": candidates,
                "error": str(exc),
                "MenuType": MenuType,
                "MenuStatus": MenuStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/menus", status_code=302)


@router.get("/{menu_id}/edit", name="admin.menus.edit")
async def edit_menu_form(
    menu_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    menu = await menu_repo.get_by_id(session, menu_id)
    if menu is None:
        return RedirectResponse("/admin/menus", status_code=302)
    candidates = await menu_repo.list_for_select(session)
    return templates.TemplateResponse(
        request,
        "admin/menus/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "menu": menu,
            "form": {
                "code": menu.code,
                "name": menu.name,
                "type": int(menu.type),
                "parent_id": menu.parent_id,
                "path": menu.path or "",
                "component": menu.component or "",
                "icon": menu.icon or "",
                "sort_order": menu.sort_order,
                "visible": menu.visible,
                "status": int(menu.status),
            },
            "parent_candidates": candidates,
            "error": None,
            "MenuType": MenuType,
            "MenuStatus": MenuStatus,
        },
    )


@router.post("/{menu_id}/edit", name="admin.menus.update")
async def update_menu_submit(
    menu_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    type_value: Annotated[int, Form(alias="type")] = int(MenuType.MENU),
    parent_id: Annotated[str, Form()] = "",
    path: Annotated[str, Form(max_length=255)] = "",
    component: Annotated[str, Form(max_length=255)] = "",
    icon: Annotated[str, Form(max_length=64)] = "",
    sort_order: Annotated[int, Form()] = 0,
    visible: Annotated[str, Form()] = "",
    status_value: Annotated[int, Form(alias="status")] = int(MenuStatus.ACTIVE),
) -> Response:
    parent_pk = _parent_id_from_form(parent_id)
    try:
        payload = MenuUpdate(
            name=name,
            type=MenuType(type_value),
            parent_id=parent_pk if parent_pk is not None else 0,  # 0 表示改回根
            path=path or None,
            component=component or None,
            icon=icon or None,
            sort_order=sort_order,
            visible=visible == "on",
            status=MenuStatus(status_value),
        )
        await menu_service.update_menu(session, menu_id, payload, operator_id=current.id)
    except (
        MenuNotFoundError,
        MenuParentInvalidError,
        MenuCycleError,
        ValueError,
    ) as exc:
        menu = await menu_repo.get_by_id(session, menu_id)
        candidates = await menu_repo.list_for_select(session)
        return templates.TemplateResponse(
            request,
            "admin/menus/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "menu": menu,
                "form": {
                    "code": menu.code if menu else "",
                    "name": name,
                    "type": type_value,
                    "parent_id": parent_pk,
                    "path": path,
                    "component": component,
                    "icon": icon,
                    "sort_order": sort_order,
                    "visible": visible == "on",
                    "status": status_value,
                },
                "parent_candidates": candidates,
                "error": str(exc),
                "MenuType": MenuType,
                "MenuStatus": MenuStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/menus", status_code=302)


@router.post("/{menu_id}/delete", name="admin.menus.delete")
async def delete_menu_submit(
    menu_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    try:
        await menu_service.delete_menu(session, menu_id, operator_id=current.id)
    except MenuNotFoundError:
        return RedirectResponse("/admin/menus", status_code=302)
    except (MenuHasChildrenError, MenuInUseError) as exc:
        return admin_redirect("/admin/menus", error=str(exc))
    await session.commit()
    return RedirectResponse("/admin/menus", status_code=302)
