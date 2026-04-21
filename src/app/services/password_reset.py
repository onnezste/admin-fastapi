"""密码重置流程：forgot → 发邮件带一次性 token → reset → 落库新密码。

安全要点：
- 明文 token 只出现在邮件正文里一次；DB 只存 SHA-256 hash；
- 每次成功申请会把同账号**过去未用**的 token 全部标 used，防重复链接；
- 验证时必须：未过期 + 未 used；成功后立刻 used_at=now + 写新密码；
- 路由层**不暴露"账号是否存在"**：无论邮箱/手机号是否命中，一律返回统一文案；
- 改密后吊销该账号所有当前 JWT（与主动改密一致）。
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.member import Member
from app.models.password_reset_token import AccountType, PasswordResetToken
from app.models.user import User

_TOKEN_TTL = timedelta(hours=1)
_TOKEN_BYTES = 32  # urlsafe 长度 ~43 字符


def _hash_token(raw: str) -> str:
    """SHA-256(raw) hex；token 不可逆，DB 泄露也只能看 hash。"""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _generate_token() -> tuple[str, str]:
    """返回 (raw, hash)。raw 仅给邮件用，绝不落库。"""
    raw = secrets.token_urlsafe(_TOKEN_BYTES)
    return raw, _hash_token(raw)


async def _invalidate_pending(
    session: AsyncSession,
    account_type: AccountType,
    account_id: int,
) -> None:
    """把同账号过去未 used 的 token 全部标 used，防重复链接滥用。"""
    stmt = select(PasswordResetToken).where(
        PasswordResetToken.account_type == account_type,
        PasswordResetToken.account_id == account_id,
        col(PasswordResetToken.used_at).is_(None),
    )
    now = datetime.now(UTC)
    for row in (await session.execute(stmt)).scalars().all():
        row.used_at = now
        session.add(row)


async def issue_token_for_user(
    session: AsyncSession,
    user: User,
    *,
    requested_ip: str | None = None,
) -> str:
    """为后台用户签一条重置 token，返回明文 raw（仅供调用方发邮件用）。"""
    assert user.id is not None
    await _invalidate_pending(session, AccountType.USER, user.id)
    raw, token_hash = _generate_token()
    session.add(
        PasswordResetToken(
            account_type=AccountType.USER,
            account_id=user.id,
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + _TOKEN_TTL,
            requested_ip=requested_ip,
        )
    )
    await session.flush()
    return raw


async def issue_token_for_member(
    session: AsyncSession,
    member: Member,
    *,
    requested_ip: str | None = None,
) -> str:
    """为 C 端会员签一条重置 token。"""
    assert member.id is not None
    await _invalidate_pending(session, AccountType.MEMBER, member.id)
    raw, token_hash = _generate_token()
    session.add(
        PasswordResetToken(
            account_type=AccountType.MEMBER,
            account_id=member.id,
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + _TOKEN_TTL,
            requested_ip=requested_ip,
        )
    )
    await session.flush()
    return raw


class InvalidResetTokenError(Exception):
    """token 无效 / 过期 / 已用。"""


async def _consume_token(
    session: AsyncSession,
    raw: str,
    account_type: AccountType,
) -> PasswordResetToken:
    """校验并立即消费 token；调用方负责事务 commit。"""
    token_hash = _hash_token(raw)
    stmt = select(PasswordResetToken).where(
        PasswordResetToken.account_type == account_type,
        PasswordResetToken.token_hash == token_hash,
    )
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise InvalidResetTokenError("重置链接无效")
    if row.used_at is not None:
        raise InvalidResetTokenError("重置链接已被使用")
    if row.expires_at <= datetime.now(UTC):
        raise InvalidResetTokenError("重置链接已过期，请重新申请")
    row.used_at = datetime.now(UTC)
    session.add(row)
    return row


async def reset_user_password(
    session: AsyncSession,
    raw_token: str,
    new_password: str,
) -> User:
    """按 token 找到 user，落库新密码。"""
    row = await _consume_token(session, raw_token, AccountType.USER)
    user = await session.get(User, row.account_id)
    if user is None or user.deleted_at is not None:
        raise InvalidResetTokenError("账号不存在")
    user.password_hash = hash_password(new_password)
    user.password_changed_at = datetime.now(UTC)
    session.add(user)
    await session.flush()
    return user


async def reset_member_password(
    session: AsyncSession,
    raw_token: str,
    new_password: str,
) -> Member:
    """按 token 找到 member，落库新密码。"""
    row = await _consume_token(session, raw_token, AccountType.MEMBER)
    member = await session.get(Member, row.account_id)
    if member is None or member.deleted_at is not None:
        raise InvalidResetTokenError("账号不存在")
    member.password_hash = hash_password(new_password)
    member.password_changed_at = datetime.now(UTC)
    session.add(member)
    await session.flush()
    return member
