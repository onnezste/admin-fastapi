"""部门管理 SSR 视图。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.core.db import get_session
from app.models.dept import DeptStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.repositories import dept as dept_repo
from app.schemas.dept import DeptCreate, DeptUpdate
from app.services import dept as dept_service
from app.services.dept import (
    DeptCodeTakenError,
    DeptCycleError,
    DeptHasChildrenError,
    DeptNotFoundError,
    DeptParentInvalidError,
    build_flat_indented,
)

router = APIRouter(
    prefix="/depts",
    dependencies=[Depends(admin_require_perm("system:dept"))],
)


def _parent_id_from_form(raw: str) -> int | None:
    """空串 / '0' → None；其他 → int。"""
    if raw in {"", "0"}:
        return None
    return int(raw)


@router.get("", name="admin.depts.list")
async def list_depts(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """树形缩进列表。"""
    depts = await dept_repo.list_all(session)
    return templates.TemplateResponse(
        request,
        "admin/depts/list.html",
        {
            "current_user": current,
            "items": build_flat_indented(depts),
            "DeptStatus": DeptStatus,
        },
    )


@router.get("/new", name="admin.depts.new")
async def new_dept_form(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    parent_id: int | None = None,
) -> Response:
    candidates = await dept_repo.list_for_select(session)
    return templates.TemplateResponse(
        request,
        "admin/depts/form.html",
        {
            "current_user": current,
            "mode": "new",
            "dept": None,
            "form": {
                "parent_id": parent_id,
                "sort_order": 0,
                "status": int(DeptStatus.ACTIVE),
            },
            "parent_candidates": candidates,
            "error": None,
            "DeptStatus": DeptStatus,
        },
    )


@router.post("/new", name="admin.depts.create")
async def create_dept_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Form(min_length=1, max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    parent_id: Annotated[str, Form()] = "",
    phone: Annotated[str, Form(max_length=20)] = "",
    email: Annotated[str, Form(max_length=128)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(DeptStatus.ACTIVE),
) -> Response:
    parent_pk = _parent_id_from_form(parent_id)
    form_data = {
        "code": code,
        "name": name,
        "parent_id": parent_pk,
        "phone": phone,
        "email": email,
        "sort_order": sort_order,
        "status": status_value,
    }
    try:
        payload = DeptCreate(
            code=code,
            name=name,
            parent_id=parent_pk,
            phone=phone or None,
            email=email or None,
            sort_order=sort_order,
            status=DeptStatus(status_value),
        )
        await dept_service.create_dept(session, payload, operator_id=current.id)
    except (DeptCodeTakenError, DeptParentInvalidError, ValueError) as exc:
        candidates = await dept_repo.list_for_select(session)
        return templates.TemplateResponse(
            request,
            "admin/depts/form.html",
            {
                "current_user": current,
                "mode": "new",
                "dept": None,
                "form": form_data,
                "parent_candidates": candidates,
                "error": str(exc),
                "DeptStatus": DeptStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/depts", status_code=302)


@router.get("/{dept_id}/edit", name="admin.depts.edit")
async def edit_dept_form(
    dept_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    dept = await dept_repo.get_by_id(session, dept_id)
    if dept is None:
        return RedirectResponse("/admin/depts", status_code=302)
    candidates = await dept_repo.list_for_select(session)
    return templates.TemplateResponse(
        request,
        "admin/depts/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "dept": dept,
            "form": {
                "code": dept.code,
                "name": dept.name,
                "parent_id": dept.parent_id,
                "phone": dept.phone or "",
                "email": dept.email or "",
                "sort_order": dept.sort_order,
                "status": int(dept.status),
            },
            "parent_candidates": candidates,
            "error": None,
            "DeptStatus": DeptStatus,
        },
    )


@router.post("/{dept_id}/edit", name="admin.depts.update")
async def update_dept_submit(
    dept_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    parent_id: Annotated[str, Form()] = "",
    phone: Annotated[str, Form(max_length=20)] = "",
    email: Annotated[str, Form(max_length=128)] = "",
    sort_order: Annotated[int, Form()] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(DeptStatus.ACTIVE),
) -> Response:
    parent_pk = _parent_id_from_form(parent_id)
    try:
        payload = DeptUpdate(
            name=name,
            parent_id=parent_pk if parent_pk is not None else 0,
            phone=phone or None,
            email=email or None,
            sort_order=sort_order,
            status=DeptStatus(status_value),
        )
        await dept_service.update_dept(session, dept_id, payload, operator_id=current.id)
    except (DeptNotFoundError, DeptParentInvalidError, DeptCycleError, ValueError) as exc:
        dept = await dept_repo.get_by_id(session, dept_id)
        candidates = await dept_repo.list_for_select(session)
        return templates.TemplateResponse(
            request,
            "admin/depts/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "dept": dept,
                "form": {
                    "code": dept.code if dept else "",
                    "name": name,
                    "parent_id": parent_pk,
                    "phone": phone,
                    "email": email,
                    "sort_order": sort_order,
                    "status": status_value,
                },
                "parent_candidates": candidates,
                "error": str(exc),
                "DeptStatus": DeptStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/depts", status_code=302)


@router.post("/{dept_id}/delete", name="admin.depts.delete")
async def delete_dept_submit(
    dept_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    try:
        await dept_service.delete_dept(session, dept_id, operator_id=current.id)
    except DeptNotFoundError:
        return RedirectResponse("/admin/depts", status_code=302)
    except DeptHasChildrenError as exc:
        return admin_redirect("/admin/depts", error=str(exc))
    await session.commit()
    return RedirectResponse("/admin/depts", status_code=302)
