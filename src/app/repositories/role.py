"""Role 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.role import Role, RoleStatus


async def get_by_id(
    session: AsyncSession,
    role_id: int,
    *,
    include_deleted: bool = False,
) -> Role | None:
    """按 id 查角色；默认过滤软删。"""
    stmt = select(Role).where(Role.id == role_id)
    if not include_deleted:
        stmt = stmt.where(col(Role.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_code(session: AsyncSession, code: str) -> Role | None:
    """按 code 查角色；永远过滤软删。"""
    stmt = select(Role).where(
        Role.code == code,
        col(Role.deleted_at).is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: RoleStatus | None = None,
) -> tuple[list[Role], int]:
    """分页列表 + 总数。keyword 匹配 code / name / description。"""
    base = select(Role).where(col(Role.deleted_at).is_(None))

    if status is not None:
        base = base.where(Role.status == status)

    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(Role.code).ilike(pattern),
                col(Role.name).ilike(pattern),
                col(Role.description).ilike(pattern),
            )
        )

    count_stmt = select(func.count()).select_from(base.subquery())
    total = (await session.execute(count_stmt)).scalar_one()

    page_stmt = (
        base.order_by(
            col(Role.sort_order).asc(),
            col(Role.id).desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    items = (await session.execute(page_stmt)).scalars().all()

    return list(items), total


async def list_all_active(session: AsyncSession) -> list[Role]:
    """返回所有未软删、启用的角色；供授权下拉框使用。"""
    stmt = (
        select(Role)
        .where(
            col(Role.deleted_at).is_(None),
            Role.status == RoleStatus.ACTIVE,
        )
        .order_by(col(Role.sort_order).asc(), col(Role.id).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def soft_delete(session: AsyncSession, role: Role) -> None:
    """软删。不 commit，交给上层。"""
    role.deleted_at = datetime.now(UTC)
    session.add(role)


async def code_exists(
    session: AsyncSession,
    code: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    """判断 code 是否已被占用；含软删者也算占用，防复活冲突。"""
    stmt = select(Role.id).where(Role.code == code)
    if exclude_id is not None:
        stmt = stmt.where(Role.id != exclude_id)
    return (await session.execute(stmt)).first() is not None
