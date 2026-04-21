"""管理员站内信视图：发定向 / 发广播 + 查看历史。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from starlette.responses import RedirectResponse, Response

from app.api.query import OptionalInt, OptionalStr
from app.core.db import get_session
from app.models.message import Message, MessageLevel
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.templates import templates
from app.portals.flash import flash
from app.services import messages as msg_service

router = APIRouter(
    prefix="/messages",
    dependencies=[Depends(admin_require_perm("system:message"))],
)

_PAGE_SIZE = 20


@router.get("", name="admin.messages.list")
async def list_messages(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    recipient_id: OptionalInt = None,
) -> Response:
    """已发消息列表，按时间倒序。"""
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    base = select(Message).where(col(Message.deleted_at).is_(None))
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(col(Message.title).ilike(pattern))
    if recipient_id is not None:
        base = base.where(Message.recipient_id == recipient_id)

    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    items_stmt = base.order_by(col(Message.created_at).desc()).offset(offset).limit(_PAGE_SIZE)
    items = list((await session.execute(items_stmt)).scalars().all())
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    return templates.TemplateResponse(
        request,
        "admin/messages/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "recipient_id": recipient_id,
            "MessageLevel": MessageLevel,
        },
    )


@router.get("/new", name="admin.messages.new")
async def new_form(request: Request, current: AdminUser) -> Response:
    """发消息表单页。"""
    return templates.TemplateResponse(
        request,
        "admin/messages/form.html",
        {
            "current_user": current,
            "MessageLevel": MessageLevel,
            "form": {},
            "error": None,
        },
    )


@router.post("/new", name="admin.messages.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    title: Annotated[str, Form(min_length=1, max_length=128)],
    body: Annotated[str, Form(min_length=1)],
    level: Annotated[str, Form()] = "info",
    link_url: Annotated[str, Form(max_length=255)] = "",
    broadcast: Annotated[str, Form()] = "",
    recipient_id: Annotated[str, Form()] = "",
) -> Response:
    """提交发送。broadcast=1 → 广播；否则按 recipient_id 定向。"""
    try:
        level_enum = MessageLevel(level)
    except ValueError:
        level_enum = MessageLevel.INFO
    is_broadcast = broadcast == "1"
    form_data = {
        "title": title,
        "body": body,
        "level": level,
        "link_url": link_url,
        "broadcast": "1" if is_broadcast else "",
        "recipient_id": recipient_id,
    }
    if is_broadcast:
        await msg_service.send_broadcast(
            session,
            title=title,
            body=body,
            level=level_enum,
            link_url=link_url or None,
            operator_id=current.id,
        )
    else:
        try:
            rid = int(recipient_id)
        except ValueError:
            return templates.TemplateResponse(
                request,
                "admin/messages/form.html",
                {
                    "current_user": current,
                    "MessageLevel": MessageLevel,
                    "form": form_data,
                    "error": "请填写合法的会员 ID 或勾选广播",
                },
                status_code=400,
            )
        await msg_service.send_to_member(
            session,
            recipient_id=rid,
            title=title,
            body=body,
            level=level_enum,
            link_url=link_url or None,
            operator_id=current.id,
        )
    await session.commit()
    response = RedirectResponse("/admin/messages", status_code=302)
    flash(response, "success", "消息已发送")
    return response
