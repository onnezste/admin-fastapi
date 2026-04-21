"""Member 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.member import Member, MemberStatus


async def get_by_id(
    session: AsyncSession,
    member_id: int,
    *,
    include_deleted: bool = False,
) -> Member | None:
    stmt = select(Member).where(Member.id == member_id)
    if not include_deleted:
        stmt = stmt.where(col(Member.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_login(session: AsyncSession, login: str) -> Member | None:
    """按 username / mobile / email 任一查找（用于登录）。"""
    stmt = (
        select(Member)
        .where(col(Member.deleted_at).is_(None))
        .where(
            or_(
                Member.username == login,
                Member.mobile == login,
                Member.email == login,
            )
        )
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: MemberStatus | None = None,
    level_id: int | None = None,
) -> tuple[list[Member], int]:
    base = select(Member).where(col(Member.deleted_at).is_(None))
    if status is not None:
        base = base.where(Member.status == status)
    if level_id is not None:
        base = base.where(Member.level_id == level_id)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(Member.username).ilike(pattern),
                col(Member.mobile).ilike(pattern),
                col(Member.email).ilike(pattern),
                col(Member.nickname).ilike(pattern),
            )
        )
    count_stmt = select(func.count()).select_from(base.subquery())
    total = (await session.execute(count_stmt)).scalar_one()
    page_stmt = base.order_by(col(Member.id).desc()).offset(offset).limit(limit)
    items = (await session.execute(page_stmt)).scalars().all()
    return list(items), total


async def username_exists(
    session: AsyncSession,
    username: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    stmt = select(Member.id).where(Member.username == username)
    if exclude_id is not None:
        stmt = stmt.where(Member.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def mobile_exists(
    session: AsyncSession,
    mobile: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    stmt = select(Member.id).where(Member.mobile == mobile)
    if exclude_id is not None:
        stmt = stmt.where(Member.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def email_exists(
    session: AsyncSession,
    email: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    stmt = select(Member.id).where(Member.email == email)
    if exclude_id is not None:
        stmt = stmt.where(Member.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def soft_delete(session: AsyncSession, member: Member) -> None:
    member.deleted_at = datetime.now(UTC)
    session.add(member)
