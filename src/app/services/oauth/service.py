"""OAuth 登录核心：profile → 匹配/绑定会员 → 记录身份。

三种匹配策略：
1. **老用户再次登录**：(provider, external_id) 已存在 → 直接用对应 member
2. **同邮箱自动绑定**：profile.email 与某 member.email 匹配 → 建 identity 关联
3. **新用户注册**：上面都不命中 → 建新 member（无密码，后续可设置）+ identity
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.member import Member, MemberSource, MemberStatus
from app.models.member_oauth_identity import MemberOAuthIdentity, OAuthProvider
from app.repositories import member as member_repo
from app.services.oauth.base import ExternalProfile


async def _find_identity(
    session: AsyncSession,
    provider: OAuthProvider,
    external_id: str,
) -> MemberOAuthIdentity | None:
    stmt = select(MemberOAuthIdentity).where(
        MemberOAuthIdentity.provider == provider,
        MemberOAuthIdentity.external_id == external_id,
        col(MemberOAuthIdentity.deleted_at).is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def _find_member_by_email(session: AsyncSession, email: str) -> Member | None:
    stmt = select(Member).where(
        Member.email == email,
        col(Member.deleted_at).is_(None),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


def _map_source(provider: OAuthProvider) -> MemberSource:
    if provider == OAuthProvider.WECHAT:
        return MemberSource.WECHAT
    return MemberSource.WEB


async def login_or_link(
    session: AsyncSession,
    *,
    provider: OAuthProvider,
    profile: ExternalProfile,
    client_ip: str | None = None,
) -> Member:
    """统一入口。返回绑定/新建后的 member；commit 由调用方负责。"""
    identity = await _find_identity(session, provider, profile.external_id)
    now = datetime.now(UTC)

    if identity is not None:
        member = await member_repo.get_by_id(session, identity.member_id)
        if member is None:
            # 理论上不该发生；identity 引用的 member 被硬删了
            raise RuntimeError("绑定的会员不存在，请联系管理员")
        # 同步 identity 快照
        identity.external_username = profile.username or identity.external_username
        identity.external_email = profile.email or identity.external_email
        identity.avatar_url = profile.avatar_url or identity.avatar_url
        session.add(identity)
        member.last_login_at = now
        member.last_login_ip = client_ip
        session.add(member)
        return member

    # 没有 identity；尝试按 email 自动绑定
    if profile.email:
        existing = await _find_member_by_email(session, profile.email)
        if existing is not None:
            assert existing.id is not None
            session.add(
                MemberOAuthIdentity(
                    member_id=existing.id,
                    provider=provider,
                    external_id=profile.external_id,
                    external_username=profile.username,
                    external_email=profile.email,
                    avatar_url=profile.avatar_url,
                )
            )
            existing.last_login_at = now
            existing.last_login_ip = client_ip
            session.add(existing)
            await session.flush()
            return existing

    # 新建会员（无密码）+ identity
    new_member = Member(
        username=None,
        mobile=None,
        email=profile.email,
        password_hash=None,
        nickname=profile.nickname or profile.username,
        avatar_url=profile.avatar_url,
        status=MemberStatus.ACTIVE,
        source=_map_source(provider),
        registered_at=now,
        last_login_at=now,
        last_login_ip=client_ip,
    )
    session.add(new_member)
    await session.flush()
    assert new_member.id is not None
    session.add(
        MemberOAuthIdentity(
            member_id=new_member.id,
            provider=provider,
            external_id=profile.external_id,
            external_username=profile.username,
            external_email=profile.email,
            avatar_url=profile.avatar_url,
        )
    )
    await session.flush()
    return new_member
