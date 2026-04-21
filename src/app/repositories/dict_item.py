"""DictItem 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, select

from app.models.dict_item import DictItem


async def get_by_id(
    session: AsyncSession,
    item_id: int,
    *,
    include_deleted: bool = False,
) -> DictItem | None:
    stmt = select(DictItem).where(DictItem.id == item_id)
    if not include_deleted:
        stmt = stmt.where(col(DictItem.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_by_type(
    session: AsyncSession,
    type_id: int,
) -> list[DictItem]:
    """查询某字典类型下所有未软删的条目，按排序。"""
    stmt = (
        select(DictItem)
        .where(
            DictItem.type_id == type_id,
            col(DictItem.deleted_at).is_(None),
        )
        .order_by(col(DictItem.sort_order).asc(), col(DictItem.id).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def count_by_type(session: AsyncSession, type_id: int) -> int:
    """某字典类型下的活跃条目数。"""
    stmt = (
        select(func.count())
        .select_from(DictItem)
        .where(
            DictItem.type_id == type_id,
            col(DictItem.deleted_at).is_(None),
        )
    )
    return (await session.execute(stmt)).scalar_one()


async def key_exists_in_type(
    session: AsyncSession,
    type_id: int,
    key: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    """判断同一类型下 key 是否已被占用（含软删以避免复活冲突）。"""
    stmt = select(DictItem.id).where(
        DictItem.type_id == type_id,
        DictItem.key == key,
    )
    if exclude_id is not None:
        stmt = stmt.where(DictItem.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def soft_delete(session: AsyncSession, item: DictItem) -> None:
    item.deleted_at = datetime.now(UTC)
    session.add(item)
