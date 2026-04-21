"""User 数据访问层。

提供按 id / username 查、分页列表、计数、软删等原语。业务规则（比如"不能删
最后一个超管"）不在这里实现，放 service。
"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select

from app.models.user import User, UserStatus


async def get_by_id(
    session: AsyncSession,
    user_id: int,
    *,
    include_deleted: bool = False,
) -> User | None:
    """按 id 查用户；默认过滤软删。"""
    stmt = select(User).where(User.id == user_id)
    if not include_deleted:
        stmt = stmt.where(col(User.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_username(session: AsyncSession, username: str) -> User | None:
    """按用户名查；永远过滤软删（登录场景）。"""
    stmt = select(User).where(
        User.username == username,
        col(User.deleted_at).is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_email(session: AsyncSession, email: str) -> User | None:
    """按邮箱查；用于忘记密码流程。"""
    stmt = select(User).where(
        User.email == email,
        col(User.deleted_at).is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: UserStatus | None = None,
    dept_id: int | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
) -> tuple[list[User], int]:
    """分页列表 + 同等条件的总数；返回 (items, total)。

    - keyword 模糊匹配 username / real_name / nickname / email / phone；
    - dept_id 精确过滤；传入值时只返回属于该部门的用户。
    """
    base = select(User).where(col(User.deleted_at).is_(None))

    if status is not None:
        base = base.where(User.status == status)

    if dept_id is not None:
        base = base.where(User.dept_id == dept_id)

    if keyword:
        pattern = f"%{keyword}%"
        base = base.where(
            or_(
                col(User.username).ilike(pattern),
                col(User.real_name).ilike(pattern),
                col(User.nickname).ilike(pattern),
                col(User.email).ilike(pattern),
                col(User.phone).ilike(pattern),
            )
        )

    if created_from is not None:
        base = base.where(col(User.created_at) >= created_from)
    if created_to is not None:
        base = base.where(col(User.created_at) <= created_to)

    # 统计 — 走同一个 where 条件
    count_stmt = select(func.count()).select_from(base.subquery())
    total = (await session.execute(count_stmt)).scalar_one()

    # 翻页 + 稳定排序（按 id 倒序，新增的在前）
    page_stmt = base.order_by(col(User.id).desc()).offset(offset).limit(limit)
    items = (await session.execute(page_stmt)).scalars().all()

    return list(items), total


async def soft_delete(session: AsyncSession, user: User) -> None:
    """软删：打时间戳而非物理删除。不 commit，交给上层。"""
    user.deleted_at = datetime.now(UTC)
    session.add(user)


async def username_exists(
    session: AsyncSession,
    username: str,
    *,
    exclude_id: int | None = None,
) -> bool:
    """判断用户名是否已被占用；编辑场景可用 exclude_id 排除自身。

    含软删用户一起判断，否则会出现"新建同名覆盖已删记录"的坑。
    """
    stmt = select(User.id).where(User.username == username)
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    return (await session.execute(stmt)).first() is not None
