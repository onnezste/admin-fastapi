"""审计日志只读查询。

审计是 append-only，不提供任何写 / 删接口。只给后台做筛选分页。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.audit_log import AuditLog


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    action: str | None = None,
    actor_user_id: int | None = None,
    target_type: str | None = None,
    target_id: int | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
) -> tuple[list[AuditLog], int]:
    """按条件分页查；返回 (items, total)。

    - keyword：在 actor_username / ip / detail 里模糊匹配；
    - action：支持精确匹配或前缀匹配（以 `.` 结尾时视为前缀，如 `user.` 匹配 user.* ）。
    """
    base = select(AuditLog)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(AuditLog.actor_username).ilike(pattern),
                col(AuditLog.ip).ilike(pattern),
                col(AuditLog.detail).ilike(pattern),
            )
        )
    if action:
        if action.endswith("."):
            base = base.where(col(AuditLog.action).like(f"{action}%"))
        else:
            base = base.where(AuditLog.action == action)
    if actor_user_id is not None:
        base = base.where(AuditLog.actor_user_id == actor_user_id)
    if target_type:
        base = base.where(AuditLog.target_type == target_type)
    if target_id is not None:
        base = base.where(AuditLog.target_id == target_id)
    if created_from is not None:
        base = base.where(col(AuditLog.created_at) >= created_from)
    if created_to is not None:
        base = base.where(col(AuditLog.created_at) <= created_to)

    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    rows_stmt = base.order_by(col(AuditLog.created_at).desc()).offset(offset).limit(limit)
    items = list((await session.execute(rows_stmt)).scalars().all())
    return items, total


async def get_by_id(session: AsyncSession, log_id: int) -> AuditLog | None:
    """按 id 查单条；不存在返 None。"""
    return (
        await session.execute(select(AuditLog).where(AuditLog.id == log_id))
    ).scalar_one_or_none()


async def list_distinct_actions(session: AsyncSession) -> list[str]:
    """枚举数据库里已出现过的 action，供下拉框用。"""
    stmt = select(AuditLog.action).distinct().order_by(AuditLog.action)
    return [row for row in (await session.execute(stmt)).scalars().all() if row]
