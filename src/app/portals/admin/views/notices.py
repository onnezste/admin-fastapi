"""公告管理 SSR 视图。"""

import contextlib
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalStr
from app.core.db import get_session
from app.models.notice import NoticeStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.templates import templates
from app.repositories import notice as notice_repo
from app.schemas.notice import NoticeCreate, NoticeUpdate
from app.services import notice as notice_service
from app.services.notice import NoticeNotFoundError

router = APIRouter(
    prefix="/notices",
    dependencies=[Depends(admin_require_perm("system:notice"))],
)

OptionalNoticeStatus = Annotated[NoticeStatus | None, BlankToNone]

_PAGE_SIZE = 20


def _parse_publish_at(raw: str) -> datetime | None:
    """HTML datetime-local 返回 'YYYY-MM-DDTHH:MM'；空串转 None。"""
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


@router.get("", name="admin.notices.list")
async def list_notices(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalNoticeStatus = None,
) -> Response:
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await notice_repo.list_paginated(
        session, offset=offset, limit=_PAGE_SIZE, keyword=keyword, status=status_filter
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    return templates.TemplateResponse(
        request,
        "admin/notices/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "status_filter": status_filter,
            "NoticeStatus": NoticeStatus,
        },
    )


@router.get("/new", name="admin.notices.new")
async def new_form(request: Request, current: AdminUser) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/notices/form.html",
        {
            "current_user": current,
            "mode": "new",
            "notice": None,
            "form": {"status": int(NoticeStatus.DRAFT)},
            "error": None,
            "NoticeStatus": NoticeStatus,
        },
    )


@router.post("/new", name="admin.notices.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    title: Annotated[str, Form(min_length=1, max_length=128)],
    summary: Annotated[str, Form(max_length=255)] = "",
    content: Annotated[str, Form()] = "",
    cover_url: Annotated[str, Form(max_length=255)] = "",
    publish_at: Annotated[str, Form()] = "",
    status_value: Annotated[int, Form(alias="status")] = int(NoticeStatus.DRAFT),
) -> Response:
    form_data = {
        "title": title,
        "summary": summary,
        "content": content,
        "cover_url": cover_url,
        "publish_at": publish_at,
        "status": status_value,
    }
    try:
        payload = NoticeCreate(
            title=title,
            summary=summary or None,
            content=content,
            cover_url=cover_url or None,
            publish_at=_parse_publish_at(publish_at),
            status=NoticeStatus(status_value),
        )
        await notice_service.create_notice(session, payload, operator_id=current.id)
    except ValueError as exc:
        return templates.TemplateResponse(
            request,
            "admin/notices/form.html",
            {
                "current_user": current,
                "mode": "new",
                "notice": None,
                "form": form_data,
                "error": str(exc),
                "NoticeStatus": NoticeStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/notices", status_code=302)


@router.get("/{notice_id}/edit", name="admin.notices.edit")
async def edit_form(
    notice_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    notice = await notice_repo.get_by_id(session, notice_id)
    if notice is None:
        return RedirectResponse("/admin/notices", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/notices/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "notice": notice,
            "form": {
                "title": notice.title,
                "summary": notice.summary or "",
                "content": notice.content,
                "cover_url": notice.cover_url or "",
                "publish_at": notice.publish_at.strftime("%Y-%m-%dT%H:%M")
                if notice.publish_at
                else "",
                "status": int(notice.status),
            },
            "error": None,
            "NoticeStatus": NoticeStatus,
        },
    )


@router.post("/{notice_id}/edit", name="admin.notices.update")
async def update_submit(
    notice_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    title: Annotated[str, Form(min_length=1, max_length=128)],
    summary: Annotated[str, Form(max_length=255)] = "",
    content: Annotated[str, Form()] = "",
    cover_url: Annotated[str, Form(max_length=255)] = "",
    publish_at: Annotated[str, Form()] = "",
    status_value: Annotated[int, Form(alias="status")] = int(NoticeStatus.DRAFT),
) -> Response:
    try:
        payload = NoticeUpdate(
            title=title,
            summary=summary or None,
            content=content,
            cover_url=cover_url or None,
            publish_at=_parse_publish_at(publish_at),
            status=NoticeStatus(status_value),
        )
        await notice_service.update_notice(session, notice_id, payload, operator_id=current.id)
    except (NoticeNotFoundError, ValueError) as exc:
        notice = await notice_repo.get_by_id(session, notice_id)
        return templates.TemplateResponse(
            request,
            "admin/notices/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "notice": notice,
                "form": {
                    "title": title,
                    "summary": summary,
                    "content": content,
                    "cover_url": cover_url,
                    "publish_at": publish_at,
                    "status": status_value,
                },
                "error": str(exc),
                "NoticeStatus": NoticeStatus,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/notices", status_code=302)


@router.post("/{notice_id}/delete", name="admin.notices.delete")
async def delete_submit(
    notice_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    with contextlib.suppress(NoticeNotFoundError):
        await notice_service.delete_notice(session, notice_id, operator_id=current.id)
    await session.commit()
    return RedirectResponse("/admin/notices", status_code=302)
