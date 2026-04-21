"""审计日志后台视图：列表 + 详情 + 导出。仅只读，不提供编辑/删除。"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from app.api.query import OptionalInt, OptionalStr
from app.core.db import get_session
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.repositories import audit_log as audit_repo
from app.services.export import export_rows

router = APIRouter(
    prefix="/audit-logs",
    dependencies=[Depends(admin_require_perm("system:audit"))],
)

_PAGE_SIZE = 20


def _parse_date(raw: str | None, *, end_of_day: bool = False) -> datetime | None:
    """HTML date → UTC datetime；空 / 非法 → None。"""
    if not raw:
        return None
    try:
        d = datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None
    return datetime.combine(d, time.max if end_of_day else time.min, tzinfo=UTC)


@router.get("", name="admin.audit_logs.list")
async def list_logs(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    action: OptionalStr = None,
    actor_user_id: OptionalInt = None,
    target_type: OptionalStr = None,
    target_id: OptionalInt = None,
    created_from: OptionalStr = None,
    created_to: OptionalStr = None,
) -> Response:
    """审计日志列表（按时间倒序）。"""
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await audit_repo.list_paginated(
        session,
        offset=offset,
        limit=_PAGE_SIZE,
        keyword=keyword,
        action=action,
        actor_user_id=actor_user_id,
        target_type=target_type,
        target_id=target_id,
        created_from=_parse_date(created_from),
        created_to=_parse_date(created_to, end_of_day=True),
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    action_options = await audit_repo.list_distinct_actions(session)
    return templates.TemplateResponse(
        request,
        "admin/audit_logs/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "action": action or "",
            "actor_user_id": actor_user_id,
            "target_type": target_type or "",
            "target_id": target_id,
            "created_from": created_from or "",
            "created_to": created_to or "",
            "action_options": action_options,
        },
    )


@router.get("/export", name="admin.audit_logs.export")
async def export_logs(
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    fmt: str = "csv",
    keyword: OptionalStr = None,
    action: OptionalStr = None,
    actor_user_id: OptionalInt = None,
    target_type: OptionalStr = None,
    target_id: OptionalInt = None,
    created_from: OptionalStr = None,
    created_to: OptionalStr = None,
) -> Response:
    """按当前筛选导出审计日志。上限 10 万行。"""
    if fmt not in {"csv", "xlsx"}:
        return admin_redirect("/admin/audit-logs", error="导出格式仅支持 csv / xlsx")

    items, _ = await audit_repo.list_paginated(
        session,
        offset=0,
        limit=100_000,
        keyword=keyword,
        action=action,
        actor_user_id=actor_user_id,
        target_type=target_type,
        target_id=target_id,
        created_from=_parse_date(created_from),
        created_to=_parse_date(created_to, end_of_day=True),
    )
    header: list[object] = [
        "ID",
        "时间",
        "操作者ID",
        "操作者",
        "动作",
        "目标类型",
        "目标ID",
        "IP",
        "详情",
    ]
    rows: list[list[object]] = [header]
    for r in items:
        rows.append(
            [
                r.id,
                r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                r.actor_user_id or "",
                r.actor_username or "",
                r.action,
                r.target_type or "",
                r.target_id or "",
                r.ip or "",
                r.detail or "",
            ]
        )
    body, mime, filename = export_rows(rows, fmt=fmt, basename="audit_logs")  # type: ignore[arg-type]
    return Response(
        content=body,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{log_id}", name="admin.audit_logs.detail")
async def detail(
    log_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """详情：展示 meta JSON 全字段。"""
    row = await audit_repo.get_by_id(session, log_id)
    if row is None:
        return admin_redirect("/admin/audit-logs", error="记录不存在")
    return templates.TemplateResponse(
        request,
        "admin/audit_logs/detail.html",
        {"current_user": current, "row": row},
    )
