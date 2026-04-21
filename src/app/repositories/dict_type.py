"""DictType 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.dict_type import DictType, DictTypeStatus


async def get_by_id(
    session: AsyncSession,
    type_id: int,
    *,
    include_deleted: bool = False,
) -> DictType | None:
    stmt = select(DictType).where(DictType.id == type_id)
    if not include_deleted:
        stmt = stmt.where(col(DictType.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: DictTypeStatus | None = None,
) -> tuple[list[DictType], int]:
    base = select(DictType).where(col(DictType.deleted_at).is_(None))
    if status is not None:
        base = base.where(DictType.status == status)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(DictType.code).ilike(pattern),
                col(DictType.name).ilike(pattern),
                col(DictType.description).ilike(pattern),
            )
        )
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    page_stmt = (
        base.order_by(col(DictType.sort_order).asc(), col(DictType.id).desc())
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
    stmt = select(DictType.id).where(DictType.code == code)
    if exclude_id is not None:
        stmt = stmt.where(DictType.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def soft_delete(session: AsyncSession, dict_type: DictType) -> None:
    dict_type.deleted_at = datetime.now(UTC)
    session.add(dict_type)
