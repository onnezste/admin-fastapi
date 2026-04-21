"""MemberLevel 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.member import Member
from app.models.member_level import MemberLevel, MemberLevelStatus


async def get_by_id(
    session: AsyncSession,
    level_id: int,
    *,
    include_deleted: bool = False,
) -> MemberLevel | None:
    stmt = select(MemberLevel).where(MemberLevel.id == level_id)
    if not include_deleted:
        stmt = stmt.where(col(MemberLevel.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: MemberLevelStatus | None = None,
) -> tuple[list[MemberLevel], int]:
    base = select(MemberLevel).where(col(MemberLevel.deleted_at).is_(None))
    if status is not None:
        base = base.where(MemberLevel.status == status)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(MemberLevel.code).ilike(pattern),
                col(MemberLevel.name).ilike(pattern),
            )
        )
    count_stmt = select(func.count()).select_from(base.subquery())
    total = (await session.execute(count_stmt)).scalar_one()
    page_stmt = (
        base.order_by(col(MemberLevel.sort_order).asc(), col(MemberLevel.id).asc())
        .offset(offset)
        .limit(limit)
    )
    items = (await session.execute(page_stmt)).scalars().all()
    return list(items), total


async def list_for_select(session: AsyncSession) -> list[MemberLevel]:
    """会员编辑页下拉候选：所有未软删、启用的等级，按排序升序。"""
    stmt = (
        select(MemberLevel)
        .where(col(MemberLevel.deleted_at).is_(None))
        .where(MemberLevel.status == MemberLevelStatus.ACTIVE)
        .order_by(col(MemberLevel.sort_order).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def code_exists(
    session: AsyncSession,
    code: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    stmt = select(MemberLevel.id).where(MemberLevel.code == code)
    if exclude_id is not None:
        stmt = stmt.where(MemberLevel.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def in_use(session: AsyncSession, level_id: int) -> bool:
    """是否被某个会员引用；删除前检查。"""
    stmt = select(Member.id).where(Member.level_id == level_id).limit(1)
    return (await session.execute(stmt)).first() is not None


async def soft_delete(session: AsyncSession, level: MemberLevel) -> None:
    level.deleted_at = datetime.now(UTC)
    session.add(level)
