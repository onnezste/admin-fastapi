"""登录限流 + 审计日志集成测试。"""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.security import create_access_token, hash_password
from app.models.audit_log import AuditLog
from app.models.user import User
from app.rbac import dispose_enforcer, get_enforcer


@pytest.fixture(autouse=True)
async def _reset_enforcer() -> AsyncIterator[None]:
    """每个用例前后重置 enforcer 单例。"""
    await dispose_enforcer()
    enf = await get_enforcer()
    enf.clear_policy()
    await enf.save_policy()
    yield
    await dispose_enforcer()


async def _seed_user(
    db_session: AsyncSession,
    *,
    username: str = "rl_audit_tester",
    password: str = "CorrectPass1!",
) -> User:
    user = User(username=username, password_hash=hash_password(password))
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


# ---------- 限流 ----------


async def test_login_rate_limit_blocks_after_threshold(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """连续 10 次失败在限内；第 11 次返 429。

    用不同用户名避开"同账号失败 5 次锁定"，单独验证 IP 级限流。
    """
    for i in range(10):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": f"ghost_{i}", "password": "wrong"},
        )
        assert resp.status_code == 401

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "ghost_overflow", "password": "wrong"},
    )
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers


async def test_ssr_admin_login_rate_limited_too(
    client: AsyncClient,
) -> None:
    """/admin/login SSR 路径也受同一限流保护。"""
    for i in range(10):
        resp = await client.post(
            "/admin/login",
            data={"username": f"ghost_{i}", "password": "wrong"},
        )
        # SSR 失败回渲 401 页面
        assert resp.status_code == 401

    resp = await client.post(
        "/admin/login",
        data={"username": "ghost_overflow", "password": "wrong"},
    )
    assert resp.status_code == 429


# ---------- 审计 ----------


async def test_login_success_writes_audit(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """成功登录应产生一条 action=login.success 的审计。"""
    user = await _seed_user(db_session)

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": user.username, "password": "CorrectPass1!"},
    )
    assert resp.status_code == 200

    rows = (
        (await db_session.execute(select(AuditLog).where(AuditLog.action == "login.success")))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    entry = rows[0]
    assert entry.actor_user_id == user.id
    assert entry.actor_username == user.username


async def test_login_failure_writes_audit_independently(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """密码错登录失败也要留审计（独立 commit，不随业务回滚丢掉）。"""
    await _seed_user(db_session)

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "rl_audit_tester", "password": "Wrong!"},
    )
    assert resp.status_code == 401

    rows = (
        (await db_session.execute(select(AuditLog).where(AuditLog.action == "login.failure")))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    entry = rows[0]
    assert entry.actor_user_id is None  # 失败登录未知具体是谁
    assert entry.actor_username == "rl_audit_tester"
    assert entry.detail is not None


async def test_password_change_writes_audit(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """改密成功应产生 action=password.change 的审计。"""
    user = await _seed_user(db_session, username="pw_audit", password="OldPass1!")
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user.id or 0)

    resp = await client.post(
        "/api/v1/auth/me/password",
        json={
            "old_password": "OldPass1!",
            "new_password": "NewPass2@",
            "confirm_password": "NewPass2@",
        },
    )
    assert resp.status_code == 204

    rows = (
        (await db_session.execute(select(AuditLog).where(AuditLog.action == "password.change")))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].actor_user_id == user.id
