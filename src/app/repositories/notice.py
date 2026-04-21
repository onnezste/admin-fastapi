"""Notice 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.notice import Notice, NoticeStatus


async def get_by_id(
    session: AsyncSession,
    notice_id: int,
    *,
    include_deleted: bool = False,
) -> Notice | None:
    stmt = select(Notice).where(Notice.id == notice_id)
    if not include_deleted:
        stmt = stmt.where(col(Notice.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: NoticeStatus | None = None,
) -> tuple[list[Notice], int]:
    base = select(Notice).where(col(Notice.deleted_at).is_(None))
    if status is not None:
        base = base.where(Notice.status == status)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(Notice.title).ilike(pattern),
                col(Notice.summary).ilike(pattern),
            )
        )
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    page_stmt = base.order_by(col(Notice.id).desc()).offset(offset).limit(limit)
    items = (await session.execute(page_stmt)).scalars().all()
    return list(items), total


async def soft_delete(session: AsyncSession, notice: Notice) -> None:
    notice.deleted_at = datetime.now(UTC)
    session.add(notice)


async def increment_view_count(session: AsyncSession, notice: Notice) -> None:
    """浏览计数 +1；不更新 updated_at 审计字段。"""
    notice.view_count += 1
    session.add(notice)
