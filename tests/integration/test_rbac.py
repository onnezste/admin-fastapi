"""RBAC 集成测试：Casbin enforcer + 策略同步 + enforce 判权。

前置：alembic upgrade head 建好 schema。Casbin 适配器会自动创建 casbin_rule 表。
db_session fixture 会在测试结束时清空所有业务表 + casbin_rule。
"""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.menu import Menu, MenuType
from app.models.role import Role
from app.models.role_menu import RoleMenu
from app.models.user import User
from app.models.user_role import UserRole
from app.rbac import dispose_enforcer, get_enforcer, rebuild_policies_from_db


@pytest.fixture(autouse=True)
async def _reset_enforcer() -> AsyncIterator[None]:
    """每个用例前后重置 enforcer 单例，确保 policy 内存状态干净。"""
    await dispose_enforcer()
    enf = await get_enforcer()
    enf.clear_policy()
    await enf.save_policy()
    yield
    await dispose_enforcer()


async def _create_rbac_fixture(db_session: AsyncSession) -> tuple[User, Role, Menu]:
    """造一条 user + role + menu + 关联，commit 后 Casbin 独立连接可见。"""
    user = User(username="u1", password_hash="x")
    role = Role(code="editor", name="编辑")
    menu = Menu(code="system:user:list", name="用户列表", type=MenuType.MENU)
    db_session.add_all([user, role, menu])
    await db_session.flush()

    db_session.add_all(
        [
            UserRole(user_id=user.id, role_id=role.id),  # type: ignore[arg-type]
            RoleMenu(role_id=role.id, menu_id=menu.id),  # type: ignore[arg-type]
        ]
    )
    await db_session.commit()
    return user, role, menu


async def test_rebuild_creates_p_and_g_policies(db_session: AsyncSession) -> None:
    """同步后 casbin 内存策略应含对应的 p 与 g 规则。"""
    user, _role, _menu = await _create_rbac_fixture(db_session)

    await rebuild_policies_from_db(db_session)
    enforcer = await get_enforcer()

    assert enforcer.has_policy("editor", "system:user:list", "allow") is True
    assert enforcer.has_grouping_policy(str(user.id), "editor") is True
    assert enforcer.has_policy("editor", "system:user:delete", "allow") is False


async def test_enforce_allows_permitted_action(db_session: AsyncSession) -> None:
    """用户 → 角色 → 菜单权限链通畅时，enforce 应允许。"""
    user, _role, _menu = await _create_rbac_fixture(db_session)

    await rebuild_policies_from_db(db_session)
    enforcer = await get_enforcer()

    assert enforcer.enforce(str(user.id), "system:user:list", "allow") is True


async def test_enforce_denies_action_without_permission(db_session: AsyncSession) -> None:
    """用户虽有角色，但角色未分配目标菜单时应拒绝。"""
    user, _role, _menu = await _create_rbac_fixture(db_session)

    await rebuild_policies_from_db(db_session)
    enforcer = await get_enforcer()

    assert enforcer.enforce(str(user.id), "system:user:delete", "allow") is False


async def test_superadmin_role_gets_wildcard(db_session: AsyncSession) -> None:
    """角色 code='superadmin' 的用户应通过任意权限检查（星号通配）。"""
    admin = User(username="root", password_hash="x")
    super_role = Role(code="superadmin", name="超级管理员")
    db_session.add_all([admin, super_role])
    await db_session.flush()
    db_session.add(UserRole(user_id=admin.id, role_id=super_role.id))  # type: ignore[arg-type]
    await db_session.commit()

    await rebuild_policies_from_db(db_session)
    enforcer = await get_enforcer()

    assert enforcer.enforce(str(admin.id), "anything:here", "allow") is True
    assert enforcer.enforce(str(admin.id), "another:perm", "read") is True


async def test_rebuild_is_idempotent(db_session: AsyncSession) -> None:
    """连续两次重建，最终 policy 状态应一致，不会出现重复或漏项。"""
    user, _role, _menu = await _create_rbac_fixture(db_session)

    await rebuild_policies_from_db(db_session)
    await rebuild_policies_from_db(db_session)

    enforcer = await get_enforcer()
    all_policies = enforcer.get_policy()
    assert len(all_policies) == 1
    assert enforcer.enforce(str(user.id), "system:user:list", "allow") is True
