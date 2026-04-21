"""Role 业务编排层。

关键业务规则：
- code 唯一（含软删）；创建后不可修改；
- superadmin / 系统内置角色不允许删除（保留后门，防止锁库）；
- 删除时若角色名下还有用户绑定，拒绝删除（避免用户变成"没角色"状态）。
"""

from sqlalchemy import delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, select

from app.models.menu import Menu
from app.models.role import Role
from app.models.role_menu import RoleMenu
from app.models.user_role import UserRole
from app.repositories import role as role_repo
from app.schemas.role import RoleCreate, RoleUpdate

# 永远不允许被业务操作删除的系统内置角色 code
_PROTECTED_ROLE_CODES: frozenset[str] = frozenset({"superadmin"})


class RoleServiceError(Exception):
    """Role 服务层异常基类。"""


class RoleCodeTakenError(RoleServiceError):
    """角色 code 已存在。"""

    def __init__(self, code: str) -> None:
        super().__init__(f"角色标识 {code!r} 已被占用")


class RoleNotFoundError(RoleServiceError):
    """角色不存在或已软删。"""

    def __init__(self, role_id: int) -> None:
        super().__init__(f"角色 {role_id} 不存在")


class ProtectedRoleError(RoleServiceError):
    """试图删除系统保留角色。"""

    def __init__(self, code: str) -> None:
        super().__init__(f"角色 {code!r} 为系统内置角色，不允许删除")


class RoleInUseError(RoleServiceError):
    """角色仍有用户绑定，不能删除。"""

    def __init__(self, member_count: int) -> None:
        super().__init__(f"角色名下还有 {member_count} 个用户，请先解除绑定再删除")


async def create_role(
    session: AsyncSession,
    payload: RoleCreate,
    *,
    operator_id: int | None = None,
) -> Role:
    """创建角色；code 唯一性校验后入库。"""
    if await role_repo.code_exists(session, payload.code):
        raise RoleCodeTakenError(payload.code)

    role = Role(
        code=payload.code,
        name=payload.name,
        description=payload.description,
        status=payload.status,
        sort_order=payload.sort_order,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(role)
    await session.flush()
    return role


async def update_role(
    session: AsyncSession,
    role_id: int,
    payload: RoleUpdate,
    *,
    operator_id: int | None = None,
) -> Role:
    """更新角色字段；code 不允许改。"""
    role = await role_repo.get_by_id(session, role_id)
    if role is None:
        raise RoleNotFoundError(role_id)

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(role, field, value)
    role.updated_by_id = operator_id

    session.add(role)
    await session.flush()
    return role


async def delete_role(
    session: AsyncSession,
    role_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    """软删角色。系统保留或仍有成员的角色会被拒绝。"""
    role = await role_repo.get_by_id(session, role_id)
    if role is None:
        raise RoleNotFoundError(role_id)
    if role.code in _PROTECTED_ROLE_CODES:
        raise ProtectedRoleError(role.code)

    # 不允许删除还有活跃成员的角色
    member_count = await _count_active_members(session, role_id)
    if member_count > 0:
        raise RoleInUseError(member_count)

    await role_repo.soft_delete(session, role)
    role.updated_by_id = operator_id


async def _count_active_members(session: AsyncSession, role_id: int) -> int:
    """统计该角色名下的 user_role 关联数量。"""
    stmt = select(func.count()).select_from(UserRole).where(UserRole.role_id == role_id)
    return (await session.execute(stmt)).scalar_one()


async def list_menus_for_role(session: AsyncSession, role_id: int) -> list[Menu]:
    """返回该角色拥有的所有菜单（未软删）。"""
    stmt = (
        select(Menu)
        .join(RoleMenu, col(RoleMenu.menu_id) == col(Menu.id))
        .where(
            RoleMenu.role_id == role_id,
            col(Menu.deleted_at).is_(None),
        )
        .order_by(
            col(Menu.parent_id).asc().nulls_first(),
            col(Menu.sort_order).asc(),
            col(Menu.id).asc(),
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def assign_menus_to_role(
    session: AsyncSession,
    role_id: int,
    menu_ids: list[int],
    *,
    operator_id: int | None = None,
) -> None:
    """全量替换角色的菜单绑定。

    调用方职责：
    1. 此函数不 commit；
    2. commit 成功后调用 `app.rbac.rebuild_policies_from_db(session)` 同步 Casbin。
    """
    role = await role_repo.get_by_id(session, role_id)
    if role is None:
        raise RoleNotFoundError(role_id)

    # 校验 menu_ids 都存在且未软删
    if menu_ids:
        valid_stmt = select(Menu.id).where(
            col(Menu.id).in_(menu_ids),
            col(Menu.deleted_at).is_(None),
        )
        valid_ids: set[int] = {
            m_id for m_id in (await session.execute(valid_stmt)).scalars().all() if m_id is not None
        }
    else:
        valid_ids = set()
    expected = set(menu_ids)
    if expected - valid_ids:
        raise ValueError(f"非法或软删的菜单 id：{sorted(expected - valid_ids)}")

    current_stmt = select(RoleMenu.menu_id).where(RoleMenu.role_id == role_id)
    current_ids = {m_id for m_id in (await session.execute(current_stmt)).scalars().all()}

    to_add = expected - current_ids
    to_remove = current_ids - expected

    if to_remove:
        await session.execute(
            sa_delete(RoleMenu).where(
                col(RoleMenu.role_id) == role_id,
                col(RoleMenu.menu_id).in_(to_remove),
            )
        )
    for mid in to_add:
        session.add(RoleMenu(role_id=role_id, menu_id=mid, created_by_id=operator_id))

    await session.flush()
