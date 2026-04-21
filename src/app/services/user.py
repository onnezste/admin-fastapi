"""User 业务编排层。

职责：
- 组合 repository 实现 CRUD；
- 强制业务不变量（用户名唯一、软删最后一个超管、密码哈希加密等）；
- 不处理鉴权（由 API/portal 层 deps 完成）；
- 不管理事务（由 API/portal 层控制 commit/rollback）。
"""

from sqlalchemy import delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.role import Role
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.repositories import user as user_repo
from app.schemas.user import UserCreate, UserUpdate
from app.services.audit_diff import log_change, snapshot

_SUPERADMIN_ROLE_CODE = "superadmin"


class UserServiceError(Exception):
    """User 服务层异常基类；API 层按具体子类映射状态码。"""


class UsernameTakenError(UserServiceError):
    """用户名已被占用（含软删者）。"""

    def __init__(self, username: str) -> None:
        super().__init__(f"用户名 {username!r} 已被占用")


class UserNotFoundError(UserServiceError):
    """目标用户不存在或已被软删。"""

    def __init__(self, user_id: int) -> None:
        super().__init__(f"用户 {user_id} 不存在")


class LastSuperadminError(UserServiceError):
    """试图删除最后一个活跃超级管理员；拒绝以防锁库。"""

    def __init__(self) -> None:
        super().__init__("不能删除最后一个超级管理员")


async def create_user(
    session: AsyncSession,
    payload: UserCreate,
    *,
    operator_id: int | None = None,
) -> User:
    """创建用户；校验用户名唯一后哈希密码入库。operator_id 用于审计字段。"""
    if await user_repo.username_exists(session, payload.username):
        raise UsernameTakenError(payload.username)

    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        real_name=payload.real_name,
        nickname=payload.nickname,
        email=payload.email,
        phone=payload.phone,
        avatar_url=payload.avatar_url,
        status=payload.status,
        dept_id=payload.dept_id,
        position_id=payload.position_id,
        level_id=payload.level_id,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(user)
    await session.flush()
    await log_change(
        session,
        action="user.create",
        target_type="user",
        target_id=user.id,
        before=None,
        after=snapshot(user),
        actor_user_id=operator_id,
    )
    return user


async def update_user(
    session: AsyncSession,
    user_id: int,
    payload: UserUpdate,
    *,
    operator_id: int | None = None,
) -> User:
    """更新用户档案字段；禁止改 username / password。"""
    user = await user_repo.get_by_id(session, user_id)
    if user is None:
        raise UserNotFoundError(user_id)

    before = snapshot(user)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(user, field, value)
    user.updated_by_id = operator_id

    session.add(user)
    await session.flush()
    await log_change(
        session,
        action="user.update",
        target_type="user",
        target_id=user.id,
        before=before,
        after=snapshot(user),
        actor_user_id=operator_id,
    )
    return user


async def delete_user(
    session: AsyncSession,
    user_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    """软删用户。拒绝删除最后一个活跃超级管理员。"""
    user = await user_repo.get_by_id(session, user_id)
    if user is None:
        raise UserNotFoundError(user_id)

    if await _is_last_active_superadmin(session, user_id):
        raise LastSuperadminError

    before = snapshot(user)
    await user_repo.soft_delete(session, user)
    user.updated_by_id = operator_id
    await log_change(
        session,
        action="user.delete",
        target_type="user",
        target_id=user.id,
        before=before,
        after=snapshot(user),  # after 里 deleted_at 有值
        actor_user_id=operator_id,
    )


async def bulk_set_status(
    session: AsyncSession,
    user_ids: list[int],
    status: UserStatus,
    *,
    operator_id: int | None = None,
) -> int:
    """批量修改用户状态；跳过已软删与不存在者。返回实际变更行数。"""
    if not user_ids:
        return 0
    stmt = select(User).where(
        col(User.id).in_(user_ids),
        col(User.deleted_at).is_(None),
    )
    users = list((await session.execute(stmt)).scalars().all())
    changed = 0
    for user in users:
        if user.status == status:
            continue
        before = snapshot(user)
        user.status = status
        user.updated_by_id = operator_id
        session.add(user)
        await session.flush()
        await log_change(
            session,
            action="user.bulk_set_status",
            target_type="user",
            target_id=user.id,
            before=before,
            after=snapshot(user),
            actor_user_id=operator_id,
        )
        changed += 1
    return changed


async def bulk_delete(
    session: AsyncSession,
    user_ids: list[int],
    *,
    operator_id: int | None = None,
) -> int:
    """批量软删；拒绝触碰最后一个活跃超管。返回实际删除数。"""
    if not user_ids:
        return 0
    deleted = 0
    for user_id in user_ids:
        user = await user_repo.get_by_id(session, user_id)
        if user is None:
            continue
        if await _is_last_active_superadmin(session, user_id):
            raise LastSuperadminError
        before = snapshot(user)
        await user_repo.soft_delete(session, user)
        user.updated_by_id = operator_id
        await log_change(
            session,
            action="user.bulk_delete",
            target_type="user",
            target_id=user.id,
            before=before,
            after=snapshot(user),
            actor_user_id=operator_id,
        )
        deleted += 1
    return deleted


async def list_roles_for_user(session: AsyncSession, user_id: int) -> list[Role]:
    """返回该用户拥有的所有角色（未软删）。"""
    stmt = (
        select(Role)
        .join(UserRole, col(UserRole.role_id) == col(Role.id))
        .where(
            UserRole.user_id == user_id,
            col(Role.deleted_at).is_(None),
        )
        .order_by(col(Role.sort_order).asc(), col(Role.id).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def assign_roles_to_user(
    session: AsyncSession,
    user_id: int,
    role_ids: list[int],
    *,
    operator_id: int | None = None,
) -> None:
    """全量替换用户的角色绑定。

    语义：传入的 role_ids 就是"期望用户现在拥有"的完整角色集合，
    之前多余的删掉，缺少的加上。

    调用方职责：
    1. 此函数不 commit；
    2. commit 成功后调用 `app.rbac.rebuild_policies_from_db(session)` 同步 Casbin。
    """
    user = await user_repo.get_by_id(session, user_id)
    if user is None:
        raise UserNotFoundError(user_id)

    # 校验角色 id 合法性（都存在且未软删）
    if role_ids:
        valid_stmt = select(Role.id).where(
            col(Role.id).in_(role_ids),
            col(Role.deleted_at).is_(None),
        )
        valid_ids: set[int] = {
            r_id for r_id in (await session.execute(valid_stmt)).scalars().all() if r_id is not None
        }
    else:
        valid_ids = set()
    expected = set(role_ids)
    if expected - valid_ids:
        raise ValueError(f"非法或软删的角色 id：{sorted(expected - valid_ids)}")

    # 当前持有的集合
    current_stmt = select(UserRole.role_id).where(UserRole.user_id == user_id)
    current_ids = {r_id for r_id in (await session.execute(current_stmt)).scalars().all()}

    to_add = expected - current_ids
    to_remove = current_ids - expected

    if to_remove:
        await session.execute(
            sa_delete(UserRole).where(
                col(UserRole.user_id) == user_id,
                col(UserRole.role_id).in_(to_remove),
            )
        )
    for rid in to_add:
        session.add(UserRole(user_id=user_id, role_id=rid, created_by_id=operator_id))

    await session.flush()


async def _is_last_active_superadmin(session: AsyncSession, user_id: int) -> bool:
    """若 user_id 是当前唯一的、未软删的超管成员，返回 True。"""
    # 找 superadmin 角色 id
    role_stmt = select(Role.id).where(
        Role.code == _SUPERADMIN_ROLE_CODE,
        col(Role.deleted_at).is_(None),
    )
    role_id = (await session.execute(role_stmt)).scalar_one_or_none()
    if role_id is None:
        return False

    # 找该角色名下所有未软删的用户
    members_stmt = (
        select(User.id)
        .join(UserRole, col(UserRole.user_id) == col(User.id))
        .where(
            UserRole.role_id == role_id,
            col(User.deleted_at).is_(None),
        )
    )
    member_ids: set[int] = {
        row_id
        for row_id in (await session.execute(members_stmt)).scalars().all()
        if row_id is not None
    }

    return member_ids == {user_id}
