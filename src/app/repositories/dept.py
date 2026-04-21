"""Dept 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.dept import Dept, DeptStatus


async def get_by_id(
    session: AsyncSession,
    dept_id: int,
    *,
    include_deleted: bool = False,
) -> Dept | None:
    stmt = select(Dept).where(Dept.id == dept_id)
    if not include_deleted:
        stmt = stmt.where(col(Dept.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_all(session: AsyncSession) -> list[Dept]:
    """全量未软删部门，按 parent_id + sort_order 前序排序。"""
    stmt = (
        select(Dept)
        .where(col(Dept.deleted_at).is_(None))
        .order_by(
            col(Dept.parent_id).asc().nulls_first(),
            col(Dept.sort_order).asc(),
            col(Dept.id).asc(),
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: DeptStatus | None = None,
) -> tuple[list[Dept], int]:
    """扁平分页列表 + 计数；keyword 匹配 code / name / phone / email。"""
    base = select(Dept).where(col(Dept.deleted_at).is_(None))
    if status is not None:
        base = base.where(Dept.status == status)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(Dept.code).ilike(pattern),
                col(Dept.name).ilike(pattern),
                col(Dept.phone).ilike(pattern),
                col(Dept.email).ilike(pattern),
            )
        )
    count_stmt = select(func.count()).select_from(base.subquery())
    total = (await session.execute(count_stmt)).scalar_one()
    page_stmt = (
        base.order_by(col(Dept.sort_order).asc(), col(Dept.id).desc()).offset(offset).limit(limit)
    )
    items = (await session.execute(page_stmt)).scalars().all()
    return list(items), total


async def code_exists(
    session: AsyncSession,
    code: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    stmt = select(Dept.id).where(Dept.code == code)
    if exclude_id is not None:
        stmt = stmt.where(Dept.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def count_children(session: AsyncSession, dept_id: int) -> int:
    stmt = (
        select(func.count())
        .select_from(Dept)
        .where(Dept.parent_id == dept_id, col(Dept.deleted_at).is_(None))
    )
    return (await session.execute(stmt)).scalar_one()


async def list_for_select(session: AsyncSession) -> list[Dept]:
    """下拉候选：启用且未软删。"""
    stmt = (
        select(Dept)
        .where(col(Dept.deleted_at).is_(None), Dept.status == DeptStatus.ACTIVE)
        .order_by(
            col(Dept.parent_id).asc().nulls_first(),
            col(Dept.sort_order).asc(),
            col(Dept.id).asc(),
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def soft_delete(session: AsyncSession, dept: Dept) -> None:
    dept.deleted_at = datetime.now(UTC)
    session.add(dept)
