"""Menu 数据访问层。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, select

from app.models.menu import Menu, MenuStatus


async def get_by_id(
    session: AsyncSession,
    menu_id: int,
    *,
    include_deleted: bool = False,
) -> Menu | None:
    """按 id 查菜单；默认过滤软删。"""
    stmt = select(Menu).where(Menu.id == menu_id)
    if not include_deleted:
        stmt = stmt.where(col(Menu.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_code(session: AsyncSession, code: str) -> Menu | None:
    """按 code 查；永远过滤软删。"""
    stmt = select(Menu).where(
        Menu.code == code,
        col(Menu.deleted_at).is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_all(session: AsyncSession) -> list[Menu]:
    """拉出所有未软删菜单；调用方可据此构造树。

    按 (parent_id NULLS FIRST, sort_order, id) 排序，便于稳定树渲染。
    """
    stmt = (
        select(Menu)
        .where(col(Menu.deleted_at).is_(None))
        .order_by(
            col(Menu.parent_id).asc().nulls_first(),
            col(Menu.sort_order).asc(),
            col(Menu.id).asc(),
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def code_exists(
    session: AsyncSession,
    code: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    """判断 code 是否已被占用（含软删者也算）。"""
    stmt = select(Menu.id).where(Menu.code == code)
    if exclude_id is not None:
        stmt = stmt.where(Menu.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def count_children(session: AsyncSession, menu_id: int) -> int:
    """统计直接子节点数量。"""
    stmt = (
        select(func.count())
        .select_from(Menu)
        .where(
            Menu.parent_id == menu_id,
            col(Menu.deleted_at).is_(None),
        )
    )
    return (await session.execute(stmt)).scalar_one()


async def list_for_select(session: AsyncSession) -> list[Menu]:
    """给表单下拉用：所有未软删、启用的菜单。"""
    stmt = (
        select(Menu)
        .where(
            col(Menu.deleted_at).is_(None),
            Menu.status == MenuStatus.ACTIVE,
        )
        .order_by(
            col(Menu.parent_id).asc().nulls_first(),
            col(Menu.sort_order).asc(),
            col(Menu.id).asc(),
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def soft_delete(session: AsyncSession, menu: Menu) -> None:
    """软删，不 commit。"""
    menu.deleted_at = datetime.now(UTC)
    session.add(menu)
