"""密码重置流程端到端集成测试。"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from tests.factories import MemberFactory, UserFactory, persist

from app.core.security import verify_password
from app.models.password_reset_token import AccountType, PasswordResetToken
from app.services import password_reset as reset_service
from app.services.password_reset import InvalidResetTokenError


async def _fetch_latest_token(
    db_session: AsyncSession,
    account_type: AccountType,
    account_id: int,
) -> PasswordResetToken | None:
    stmt = (
        select(PasswordResetToken)
        .where(
            PasswordResetToken.account_type == account_type,
            PasswordResetToken.account_id == account_id,
        )
        .order_by(col(PasswordResetToken.id).desc())
        .limit(1)
    )
    return (await db_session.execute(stmt)).scalar_one_or_none()


# ---------- C 端会员 ----------


async def test_member_forgot_password_same_response_for_unknown_email(
    client: AsyncClient,
) -> None:
    """未注册邮箱返 202 + 相同文案，防账号枚举。"""
    resp = await client.post(
        "/api/v1/member-auth/forgot-password",
        json={"email": "nobody@example.com"},
    )
    assert resp.status_code == 202
    assert "已发送" in resp.json()["detail"]


async def test_member_full_reset_flow(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """申请 → 取 token → 重置 → 新密码可登录 → 旧 token 重用被拒。"""
    member = await persist(
        db_session,
        MemberFactory.build(username="reset_me", email="reset_me@example.com"),
    )
    assert member.id is not None

    # 先调一次 forgot-password 让 API 完成 log + enqueue（验证路径无异常）
    resp = await client.post(
        "/api/v1/member-auth/forgot-password",
        json={"email": member.email},
    )
    assert resp.status_code == 202

    # 直接 service 层签一条 raw 出来做端到端（API 不返 raw token）
    new_raw = await reset_service.issue_token_for_member(db_session, member)
    await db_session.commit()

    resp = await client.post(
        "/api/v1/member-auth/reset-password",
        json={"token": new_raw, "new_password": "BrandNew123!"},
    )
    assert resp.status_code == 204

    login = await client.post(
        "/api/v1/member-auth/login",
        json={"login": member.username, "password": "BrandNew123!"},
    )
    assert login.status_code == 200

    reuse = await client.post(
        "/api/v1/member-auth/reset-password",
        json={"token": new_raw, "new_password": "AnotherPass456!"},
    )
    assert reuse.status_code == 400
    assert "已被使用" in reuse.text


async def test_member_expired_token_rejected(db_session: AsyncSession) -> None:
    member = await persist(
        db_session,
        MemberFactory.build(username="expire_me", email="expire@example.com"),
    )
    assert member.id is not None
    raw = await reset_service.issue_token_for_member(db_session, member)

    row = await _fetch_latest_token(db_session, AccountType.MEMBER, member.id)
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.add(row)
    await db_session.commit()

    with pytest.raises(InvalidResetTokenError):
        await reset_service.reset_member_password(db_session, raw, "WhatEver123!")


async def test_invalidating_previous_tokens_on_new_request(
    db_session: AsyncSession,
) -> None:
    """同一账号第二次申请会把前一次的 token 标 used，防止多链接并存。"""
    member = await persist(
        db_session,
        MemberFactory.build(username="multi_req", email="multi@example.com"),
    )
    assert member.id is not None

    raw_1 = await reset_service.issue_token_for_member(db_session, member)
    await reset_service.issue_token_for_member(db_session, member)
    await db_session.commit()

    with pytest.raises(InvalidResetTokenError):
        await reset_service.reset_member_password(db_session, raw_1, "AnyPass123!")


# ---------- 后台用户 ----------


async def test_user_full_reset_flow(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    user = await persist(
        db_session,
        UserFactory.build(username="admin_reset", email="admin_reset@example.com"),
    )
    assert user.id is not None

    raw = await reset_service.issue_token_for_user(db_session, user)
    await db_session.commit()

    resp = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": raw, "new_password": "NewSuperPass123!"},
    )
    assert resp.status_code == 204

    login = await client.post(
        "/api/v1/auth/login",
        json={"username": user.username, "password": "NewSuperPass123!"},
    )
    assert login.status_code == 200

    # 强制从 DB 重读：API 在另一 session 里 commit 了新密码
    db_session.expire(user)
    await db_session.refresh(user)
    assert verify_password("NewSuperPass123!", user.password_hash)
    assert not verify_password("TestPass123!", user.password_hash)
