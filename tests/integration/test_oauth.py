"""OAuth 核心服务测试：三种场景（新建 / 同邮箱绑定 / 重复登录）。

provider HTTP 调用不做真实发请求 —— 直接调 service.login_or_link 传
伪造的 ExternalProfile。路由层涉及外部跳转，留 manual 验证。
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from tests.factories import MemberFactory, persist

from app.models.member import Member
from app.models.member_oauth_identity import MemberOAuthIdentity, OAuthProvider
from app.services.oauth import login_or_link
from app.services.oauth.base import ExternalProfile


async def test_new_user_via_oauth_creates_member_and_identity(
    db_session: AsyncSession,
) -> None:
    profile = ExternalProfile(
        external_id="gh-12345",
        username="octocat",
        email="octo@example.com",
        nickname="The Octocat",
        avatar_url="https://avatars.githubusercontent.com/u/12345?v=4",
    )
    member = await login_or_link(db_session, provider=OAuthProvider.GITHUB, profile=profile)
    await db_session.commit()

    # 新建了 member + 绑定
    assert member.id is not None
    assert member.email == "octo@example.com"
    assert member.nickname == "The Octocat"

    identities = (
        (
            await db_session.execute(
                select(MemberOAuthIdentity).where(MemberOAuthIdentity.member_id == member.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(identities) == 1
    assert identities[0].provider == OAuthProvider.GITHUB
    assert identities[0].external_id == "gh-12345"


async def test_existing_email_member_gets_linked(db_session: AsyncSession) -> None:
    """同邮箱的已有 member 应被自动绑上 OAuth identity。"""
    existing = await persist(
        db_session,
        MemberFactory.build(
            username="pre_existing",
            email="reuse@example.com",
        ),
    )
    assert existing.id is not None

    profile = ExternalProfile(
        external_id="gh-reuse",
        username="reuse",
        email="reuse@example.com",
        nickname="Reuse",
    )
    member = await login_or_link(db_session, provider=OAuthProvider.GITHUB, profile=profile)
    await db_session.commit()

    # 没建新 member
    assert member.id == existing.id
    # identity 建了
    ident = (
        await db_session.execute(
            select(MemberOAuthIdentity).where(
                MemberOAuthIdentity.provider == OAuthProvider.GITHUB,
                MemberOAuthIdentity.external_id == "gh-reuse",
            )
        )
    ).scalar_one()
    assert ident.member_id == existing.id


async def test_repeat_oauth_login_uses_same_member(db_session: AsyncSession) -> None:
    """同一 (provider, external_id) 再次登录应复用旧 member + 更新 last_login_at。"""
    profile = ExternalProfile(
        external_id="gh-same",
        username="same",
        email="same@example.com",
        nickname="Same",
    )
    first = await login_or_link(db_session, provider=OAuthProvider.GITHUB, profile=profile)
    await db_session.commit()
    first_id = first.id

    second = await login_or_link(db_session, provider=OAuthProvider.GITHUB, profile=profile)
    await db_session.commit()

    assert second.id == first_id
    # identity 只有一条
    count = (
        (
            await db_session.execute(
                select(MemberOAuthIdentity).where(MemberOAuthIdentity.external_id == "gh-same")
            )
        )
        .scalars()
        .all()
    )
    assert len(count) == 1


async def test_different_providers_can_coexist_for_same_member(
    db_session: AsyncSession,
) -> None:
    """同一 member 可以有 GitHub + WeChat 两条 identity。"""
    gh_profile = ExternalProfile(
        external_id="gh-multi",
        email="multi@example.com",
        nickname="Multi",
    )
    member = await login_or_link(db_session, provider=OAuthProvider.GITHUB, profile=gh_profile)
    await db_session.commit()

    # 同邮箱的微信 profile 会被 email 自动绑到同一 member
    wx_profile = ExternalProfile(
        external_id="wx-multi",
        email="multi@example.com",
        nickname="Multi WX",
    )
    member2 = await login_or_link(db_session, provider=OAuthProvider.WECHAT, profile=wx_profile)
    await db_session.commit()

    assert member.id == member2.id
    idents = (
        (
            await db_session.execute(
                select(MemberOAuthIdentity)
                .where(MemberOAuthIdentity.member_id == member.id)
                .order_by(col(MemberOAuthIdentity.id).asc())
            )
        )
        .scalars()
        .all()
    )
    assert {i.provider for i in idents} == {OAuthProvider.GITHUB, OAuthProvider.WECHAT}


async def test_member_created_via_oauth_has_no_password(
    db_session: AsyncSession,
) -> None:
    """OAuth 新建的 member 不设置密码，普通登录会被 authenticate_member 拒。"""
    profile = ExternalProfile(external_id="nopw-1", nickname="NoPw")
    member = await login_or_link(db_session, provider=OAuthProvider.GITHUB, profile=profile)
    await db_session.commit()

    refreshed = await db_session.get(Member, member.id)
    assert refreshed is not None
    assert refreshed.password_hash is None
