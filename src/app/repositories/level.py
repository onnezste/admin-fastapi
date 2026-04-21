"""Level 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.level import Level, LevelStatus


async def get_by_id(
    session: AsyncSession,
    level_id: int,
    *,
    include_deleted: bool = False,
) -> Level | None:
    stmt = select(Level).where(Level.id == level_id)
    if not include_deleted:
        stmt = stmt.where(col(Level.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: LevelStatus | None = None,
) -> tuple[list[Level], int]:
    base = select(Level).where(col(Level.deleted_at).is_(None))
    if status is not None:
        base = base.where(Level.status == status)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(Level.code).ilike(pattern),
                col(Level.name).ilike(pattern),
                col(Level.description).ilike(pattern),
            )
        )
    count_stmt = select(func.count()).select_from(base.subquery())
    total = (await session.execute(count_stmt)).scalar_one()
    page_stmt = (
        base.order_by(col(Level.sort_order).asc(), col(Level.id).desc()).offset(offset).limit(limit)
    )
    items = (await session.execute(page_stmt)).scalars().all()
    return list(items), total


async def code_exists(
    session: AsyncSession,
    code: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    stmt = select(Level.id).where(Level.code == code)
    if exclude_id is not None:
        stmt = stmt.where(Level.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def soft_delete(session: AsyncSession, level: Level) -> None:
    level.deleted_at = datetime.now(UTC)
    session.add(level)
