"""Polyfactory 工厂：SQLModel 模型的 fake 数据生成器。

用法：
    from tests.factories import UserFactory, MemberFactory

    user = UserFactory.build()  # 纯内存对象
    session.add(user); await session.commit()

    # 持久化 + 返回 id
    user = await UserFactory.create_async(session=session)

设计约定：
- 所有工厂继承 `_SQLModelFactory`（默认 `__set_as_default_factory_for_type__ = True`
  让嵌套模型也自动 fake）；
- 敏感字段（password_hash）走固定值，避免每次生成重算 argon2 开销；
- 唯一字段（username / email）用 Faker 的 `unique`，避免同一测试里撞名。
"""

from typing import Any

from polyfactory.factories.pydantic_factory import ModelFactory
from polyfactory.fields import Use
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.member import Member, MemberGender, MemberSource, MemberStatus
from app.models.member_level import MemberLevel, MemberLevelStatus
from app.models.menu import Menu, MenuStatus, MenuType
from app.models.role import Role, RoleStatus
from app.models.user import User, UserStatus

# 固定密码哈希（密文"TestPass123!"），避免每次测试都重算 argon2（~200ms）
_FIXED_PASSWORD = "TestPass123!"
_FIXED_PASSWORD_HASH = hash_password(_FIXED_PASSWORD)


class _SQLModelFactory(ModelFactory):  # type: ignore[type-arg]
    """SQLModel 通用基类：关掉一些默认行为让 Alembic autogen 的字段更好用。"""

    __is_base_factory__ = True
    __allow_none_optionals__ = 0.0  # Optional 字段默认不给 None，减少测试用例意外


class UserFactory(_SQLModelFactory):
    __model__ = User
    __set_as_default_factory_for_type__ = True

    # 不自动产生主键/时间戳/审计字段，让 DB 默认值接管
    id = None
    created_by_id = None
    updated_by_id = None
    deleted_at = None
    last_login_at = None
    last_login_ip = None
    password_changed_at = None
    dept_id = None
    position_id = None
    level_id = None
    avatar_url = None

    password_hash = Use(lambda: _FIXED_PASSWORD_HASH)
    status = Use(lambda: UserStatus.ACTIVE)


class RoleFactory(_SQLModelFactory):
    __model__ = Role
    __set_as_default_factory_for_type__ = True

    id = None
    created_by_id = None
    updated_by_id = None
    deleted_at = None
    status = Use(lambda: RoleStatus.ACTIVE)


class MenuFactory(_SQLModelFactory):
    __model__ = Menu
    __set_as_default_factory_for_type__ = True

    id = None
    created_by_id = None
    updated_by_id = None
    deleted_at = None
    parent_id = None
    path = None
    component = None
    icon = None
    type = Use(lambda: MenuType.MENU)
    status = Use(lambda: MenuStatus.ACTIVE)
    sort_order = 0
    visible = True


class MemberLevelFactory(_SQLModelFactory):
    __model__ = MemberLevel
    __set_as_default_factory_for_type__ = True

    id = None
    created_by_id = None
    updated_by_id = None
    deleted_at = None
    status = Use(lambda: MemberLevelStatus.ACTIVE)
    min_points = 0
    discount_rate = 1000
    benefits = None
    description = None
    sort_order = 0


class MemberFactory(_SQLModelFactory):
    __model__ = Member
    __set_as_default_factory_for_type__ = True

    id = None
    created_by_id = None
    updated_by_id = None
    deleted_at = None
    last_login_at = None
    last_login_ip = None
    password_changed_at = None
    level_id = None
    avatar_url = None
    birthday = None
    bio = None
    mobile = None
    email = None

    password_hash = Use(lambda: _FIXED_PASSWORD_HASH)
    status = Use(lambda: MemberStatus.ACTIVE)
    gender = Use(lambda: MemberGender.UNKNOWN)
    source = Use(lambda: MemberSource.WEB)
    points = 0


# 常用密码（测试用）
TEST_PASSWORD = _FIXED_PASSWORD


async def persist(session: AsyncSession, instance: Any) -> Any:
    """小工具：把工厂产出的对象入库并 commit；返回已 refresh 的实例。"""
    session.add(instance)
    await session.commit()
    await session.refresh(instance)
    return instance
