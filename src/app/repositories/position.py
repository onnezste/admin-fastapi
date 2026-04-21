"""Position 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.position import Position, PositionStatus


async def get_by_id(
    session: AsyncSession,
    position_id: int,
    *,
    include_deleted: bool = False,
) -> Position | None:
    stmt = select(Position).where(Position.id == position_id)
    if not include_deleted:
        stmt = stmt.where(col(Position.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: PositionStatus | None = None,
) -> tuple[list[Position], int]:
    base = select(Position).where(col(Position.deleted_at).is_(None))
    if status is not None:
        base = base.where(Position.status == status)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(Position.code).ilike(pattern),
                col(Position.name).ilike(pattern),
                col(Position.description).ilike(pattern),
            )
        )
    count_stmt = select(func.count()).select_from(base.subquery())
    total = (await session.execute(count_stmt)).scalar_one()
    page_stmt = (
        base.order_by(col(Position.sort_order).asc(), col(Position.id).desc())
        .offset(offset)
        .limit(limit)
    )
    items = (await session.execute(page_stmt)).scalars().all()
    return list(items), total


async def code_exists(
    session: AsyncSession,
    code: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    stmt = select(Position.id).where(Position.code == code)
    if exclude_id is not None:
        stmt = stmt.where(Position.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def soft_delete(session: AsyncSession, position: Position) -> None:
    position.deleted_at = datetime.now(UTC)
    session.add(position)
