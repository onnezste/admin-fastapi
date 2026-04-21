"""示范：用 polyfactory 工厂造测试数据，比手搓 `User(username=...)` 简洁。"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select
from tests.factories import (
    TEST_PASSWORD,
    MemberFactory,
    UserFactory,
    persist,
)

from app.core.security import verify_password
from app.models.member import Member, MemberStatus
from app.models.user import User


async def test_user_factory_produces_valid_active_user(db_session: AsyncSession) -> None:
    user = await persist(db_session, UserFactory.build())
    assert user.id is not None
    assert user.status.value == 1  # ACTIVE
    assert verify_password(TEST_PASSWORD, user.password_hash)


async def test_factory_overrides_respected(db_session: AsyncSession) -> None:
    """显式覆盖字段：造一个禁用用户。"""
    user = UserFactory.build(username="locked_sample", status=0)
    await persist(db_session, user)
    fetched = (
        await db_session.execute(select(User).where(User.username == "locked_sample"))
    ).scalar_one()
    assert int(fetched.status) == 0


async def test_member_factory_builds_standalone(db_session: AsyncSession) -> None:
    member = MemberFactory.build(username="alice_factory", mobile=None, email=None)
    await persist(db_session, member)
    fetched = (
        await db_session.execute(select(Member).where(Member.username == "alice_factory"))
    ).scalar_one()
    assert fetched.status == MemberStatus.ACTIVE
    assert verify_password(TEST_PASSWORD, fetched.password_hash or "")
