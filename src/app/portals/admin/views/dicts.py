"""数据字典 SSR 视图（类型 + 条目嵌套）。

URL 布局：
- /admin/dicts                        类型列表
- /admin/dicts/new                    新建类型
- /admin/dicts/{id}/edit              编辑类型
- /admin/dicts/{id}/delete (POST)     删除类型
- /admin/dicts/{id}/items             类型下的条目列表 + 新增/编辑/删除行为
"""

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalStr
from app.core.db import get_session
from app.models.dict_item import DictItemStatus
from app.models.dict_type import DictTypeStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.repositories import dict_item as item_repo
from app.repositories import dict_type as type_repo
from app.schemas.dict import (
    DictItemCreate,
    DictItemUpdate,
    DictTypeCreate,
    DictTypeUpdate,
)
from app.services import dict_item as item_service
from app.services import dict_type as type_service
from app.services.dict_item import (
    DictItemKeyTakenError,
    DictItemNotFoundError,
    DictTypeInvalidError,
)
from app.services.dict_type import (
    DictTypeCodeTakenError,
    DictTypeHasItemsError,
    DictTypeNotFoundError,
)

router = APIRouter(
    prefix="/dicts",
    dependencies=[Depends(admin_require_perm("system:dict"))],
)

OptionalDictTypeStatus = Annotated[DictTypeStatus | None, BlankToNone]

_PAGE_SIZE = 20


# ---------- Type 列表 / 新建 / 编辑 / 删除 ----------


@router.get("", name="admin.dicts.list")
async def list_types(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalDictTypeStatus = None,
) -> Response:
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await type_repo.list_paginated(
        session, offset=offset, limit=_PAGE_SIZE, keyword=keyword, status=status_filter
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    return templates.TemplateResponse(
        request,
        "admin/dicts/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "status_filter": status_filter,
            "DictTypeStatus": DictTypeStatus,
        },
    )


@router.get("/new", name="admin.dicts.new")
async def new_type_form(request: Request, current: AdminUser) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/dicts/form.html",
        {
            "current_user": current,
            "mode": "new",
            "dict_type": None,
            "form": {"sort_order": 0, "status": int(DictTypeStatus.ACTIVE)},
            "error": None,
            "DictTypeStatus": DictTypeStatus,
        },
    )


@router.post("/new", name="admin.dicts.create")
async def create_type_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Form(min_length=1, max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(DictTypeStatus.ACTIVE),
) -> Response:
    form_data = {
        "code": code,
        "name": name,
        "description": description,
        "sort_order": sort_order,
        "status": status_value,
    }
    try:
        payload = DictTypeCreate(
            code=code,
            name=name,
            description=description or None,
            sort_order=sort_order,
            status=DictTypeStatus(status_value),
        )
        await type_service.create_type(session, payload, operator_id=current.id)
    except (DictTypeCodeTakenError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "admin/dicts/form.html",
            {
                "current_user": current,
                "mode": "new",
                "dict_type": None,
                "form": form_data,
                "error": str(exc),
                "DictTypeStatus": DictTypeStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/dicts", status_code=302)


@router.get("/{type_id}/edit", name="admin.dicts.edit")
async def edit_type_form(
    type_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    dict_type = await type_repo.get_by_id(session, type_id)
    if dict_type is None:
        return RedirectResponse("/admin/dicts", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/dicts/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "dict_type": dict_type,
            "form": {
                "code": dict_type.code,
                "name": dict_type.name,
                "description": dict_type.description or "",
                "sort_order": dict_type.sort_order,
                "status": int(dict_type.status),
            },
            "error": None,
            "DictTypeStatus": DictTypeStatus,
        },
    )


@router.post("/{type_id}/edit", name="admin.dicts.update")
async def update_type_submit(
    type_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(DictTypeStatus.ACTIVE),
) -> Response:
    try:
        payload = DictTypeUpdate(
            name=name,
            description=description or None,
            sort_order=sort_order,
            status=DictTypeStatus(status_value),
        )
        await type_service.update_type(session, type_id, payload, operator_id=current.id)
    except (DictTypeNotFoundError, ValueError) as exc:
        dict_type = await type_repo.get_by_id(session, type_id)
        return templates.TemplateResponse(
            request,
            "admin/dicts/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "dict_type": dict_type,
                "form": {
                    "code": dict_type.code if dict_type else "",
                    "name": name,
                    "description": description,
                    "sort_order": sort_order,
                    "status": status_value,
                },
                "error": str(exc),
                "DictTypeStatus": DictTypeStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/dicts", status_code=302)


@router.post("/{type_id}/delete", name="admin.dicts.delete")
async def delete_type_submit(
    type_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    try:
        await type_service.delete_type(session, type_id, operator_id=current.id)
    except DictTypeNotFoundError:
        return RedirectResponse("/admin/dicts", status_code=302)
    except DictTypeHasItemsError as exc:
        return admin_redirect("/admin/dicts", error=str(exc))
    await session.commit()
    return RedirectResponse("/admin/dicts", status_code=302)


# ---------- Item 列表 / 新增 / 编辑 / 删除 ----------


@router.get("/{type_id}/items", name="admin.dicts.items.list")
async def list_items(
    type_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    edit_id: int | None = None,
) -> Response:
    """类型下的条目列表 + 内联表单（新建或编辑 via ?edit_id=）。"""
    dict_type = await type_repo.get_by_id(session, type_id)
    if dict_type is None:
        return RedirectResponse("/admin/dicts", status_code=302)
    items = await item_repo.list_by_type(session, type_id)

    editing = None
    if edit_id is not None:
        editing = await item_repo.get_by_id(session, edit_id)

    return templates.TemplateResponse(
        request,
        "admin/dicts/items.html",
        {
            "current_user": current,
            "dict_type": dict_type,
            "items": items,
            "editing": editing,
            "DictItemStatus": DictItemStatus,
        },
    )


@router.post("/{type_id}/items/new", name="admin.dicts.items.create")
async def create_item_submit(
    type_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    key: Annotated[str, Form(min_length=1, max_length=64)],
    label: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(DictItemStatus.ACTIVE),
) -> Response:
    try:
        payload = DictItemCreate(
            type_id=type_id,
            key=key,
            label=label,
            description=description or None,
            sort_order=sort_order,
            status=DictItemStatus(status_value),
        )
        await item_service.create_item(session, payload, operator_id=current.id)
    except (DictTypeInvalidError, DictItemKeyTakenError, ValueError) as exc:
        return admin_redirect(f"/admin/dicts/{type_id}/items", error=str(exc))
    await session.commit()
    return RedirectResponse(f"/admin/dicts/{type_id}/items", status_code=302)


@router.post("/{type_id}/items/{item_id}/edit", name="admin.dicts.items.update")
async def update_item_submit(
    type_id: int,
    item_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    label: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(DictItemStatus.ACTIVE),
) -> Response:
    try:
        payload = DictItemUpdate(
            label=label,
            description=description or None,
            sort_order=sort_order,
            status=DictItemStatus(status_value),
        )
        await item_service.update_item(session, item_id, payload, operator_id=current.id)
    except DictItemNotFoundError:
        pass
    await session.commit()
    return RedirectResponse(f"/admin/dicts/{type_id}/items", status_code=302)


@router.post("/{type_id}/items/{item_id}/delete", name="admin.dicts.items.delete")
async def delete_item_submit(
    type_id: int,
    item_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    with contextlib.suppress(DictItemNotFoundError):
        await item_service.delete_item(session, item_id, operator_id=current.id)
    await session.commit()
    return RedirectResponse(f"/admin/dicts/{type_id}/items", status_code=302)
