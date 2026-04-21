"""Config 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.config import Config, ConfigStatus


async def get_by_id(
    session: AsyncSession,
    config_id: int,
    *,
    include_deleted: bool = False,
) -> Config | None:
    stmt = select(Config).where(Config.id == config_id)
    if not include_deleted:
        stmt = stmt.where(col(Config.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_key(session: AsyncSession, key: str) -> Config | None:
    """按 key 查；供业务代码读取配置值。"""
    stmt = select(Config).where(Config.key == key, col(Config.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    group_name: str | None = None,
    status: ConfigStatus | None = None,
) -> tuple[list[Config], int]:
    base = select(Config).where(col(Config.deleted_at).is_(None))
    if status is not None:
        base = base.where(Config.status == status)
    if group_name:
        base = base.where(Config.group_name == group_name)
    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(Config.key).ilike(pattern),
                col(Config.name).ilike(pattern),
                col(Config.description).ilike(pattern),
            )
        )
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    page_stmt = (
        base.order_by(
            col(Config.group_name).asc(),
            col(Config.sort_order).asc(),
            col(Config.id).desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    items = (await session.execute(page_stmt)).scalars().all()
    return list(items), total


async def key_exists(
    session: AsyncSession,
    key: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    stmt = select(Config.id).where(Config.key == key)
    if exclude_id is not None:
        stmt = stmt.where(Config.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def soft_delete(session: AsyncSession, config: Config) -> None:
    config.deleted_at = datetime.now(UTC)
    session.add(config)
