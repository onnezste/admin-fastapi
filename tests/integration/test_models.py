"""RBAC 模型集成测试：创建/查询所有 5 张表，校验 mixin 字段默认值正常。

前置：alembic upgrade head 建好 schema；db_session fixture 自动回滚保证隔离。
"""

from datetime import UTC, datetime

import pytest
import sqlalchemy.exc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from app.models.menu import Menu, MenuStatus, MenuType
from app.models.role import Role, RoleStatus
from app.models.role_menu import RoleMenu
from app.models.user import User, UserStatus
from app.models.user_role import UserRole


async def test_user_create_and_query(db_session: AsyncSession) -> None:
    """创建 User 应自动填充 id / created_at / updated_at，默认状态 ACTIVE。"""
    user = User(username="alice", password_hash="argon2-hash-placeholder")
    db_session.add(user)
    await db_session.flush()

    assert user.id is not None
    assert user.status == UserStatus.ACTIVE
    assert user.deleted_at is None
    assert isinstance(user.created_at, datetime)
    assert user.created_at.tzinfo is not None

    result = await db_session.execute(select(User).where(User.username == "alice"))
    fetched = result.scalar_one()
    assert fetched.id == user.id


async def test_user_soft_delete_flag(db_session: AsyncSession) -> None:
    """设置 deleted_at 后 is_deleted 应为 True。"""
    user = User(username="bob", password_hash="x")
    db_session.add(user)
    await db_session.flush()

    assert user.is_deleted is False

    user.deleted_at = datetime.now(UTC)
    await db_session.flush()

    assert user.is_deleted is True


async def test_role_unique_code(db_session: AsyncSession) -> None:
    """相同 code 的第二条 Role 应被 DB 唯一约束拒绝。"""
    db_session.add(Role(code="admin", name="超级管理员"))
    await db_session.flush()

    db_session.add(Role(code="admin", name="重复"))
    # flush 会把 INSERT 发到 DB；唯一约束冲突应抛 IntegrityError（被 SQLAlchemy 包装）
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        await db_session.flush()


async def test_menu_tree_self_reference(db_session: AsyncSession) -> None:
    """Menu 通过 parent_id 自关联，可以建父子关系。"""
    parent = Menu(code="system", name="系统管理", type=MenuType.DIRECTORY)
    db_session.add(parent)
    await db_session.flush()

    child = Menu(
        parent_id=parent.id,
        code="system:user",
        name="用户管理",
        type=MenuType.MENU,
        path="/system/user",
        component="system/user/index",
    )
    db_session.add(child)
    await db_session.flush()

    assert child.parent_id == parent.id
    assert child.status == MenuStatus.ACTIVE
    assert child.visible is True


async def test_user_role_association(db_session: AsyncSession) -> None:
    """建立 User↔Role 关联，UserRole 表应能查到对应行。"""
    user = User(username="carol", password_hash="x")
    role = Role(code="editor", name="编辑")
    db_session.add_all([user, role])
    await db_session.flush()

    link = UserRole(user_id=user.id, role_id=role.id)  # type: ignore[arg-type]
    db_session.add(link)
    await db_session.flush()

    result = await db_session.execute(select(UserRole).where(UserRole.user_id == user.id))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].role_id == role.id


async def test_role_menu_association(db_session: AsyncSession) -> None:
    """建立 Role↔Menu 关联，RoleMenu 表应能查到对应行。"""
    role = Role(code="viewer", name="只读")
    menu = Menu(code="dashboard", name="仪表盘", type=MenuType.MENU, path="/dashboard")
    db_session.add_all([role, menu])
    await db_session.flush()

    link = RoleMenu(role_id=role.id, menu_id=menu.id)  # type: ignore[arg-type]
    db_session.add(link)
    await db_session.flush()

    result = await db_session.execute(select(RoleMenu).where(RoleMenu.role_id == role.id))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].menu_id == menu.id


def test_role_status_enum_values() -> None:
    """RoleStatus 枚举值显式校验，防止未来改动破坏外部契约。"""
    assert RoleStatus.DISABLED.value == 0
    assert RoleStatus.ACTIVE.value == 1
