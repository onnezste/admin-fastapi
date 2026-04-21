"""/api/v1/auth/me + /me/password 集成测试（账号中心 / 自管改密）。"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User


async def _login_user(
    db_session: AsyncSession,
    client: AsyncClient,
    *,
    username: str = "acct_tester",
    password: str = "OrigPass123!",
) -> User:
    user = User(username=username, password_hash=hash_password(password))
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user.id or 0)
    return user


async def test_patch_me_updates_profile(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    user = await _login_user(db_session, client)

    resp = await client.patch(
        "/api/v1/auth/me",
        json={"real_name": "测试用户", "nickname": "Tester"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["real_name"] == "测试用户"
    assert body["nickname"] == "Tester"
    assert body["username"] == user.username  # 不变


async def test_change_password_wrong_old_rejected(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    await _login_user(db_session, client)

    resp = await client.post(
        "/api/v1/auth/me/password",
        json={
            "old_password": "WrongOldPass",
            "new_password": "BrandNewPass1!",
            "confirm_password": "BrandNewPass1!",
        },
    )
    assert resp.status_code == 401
    assert "当前密码" in resp.json()["detail"]


async def test_change_password_mismatch_confirm_422(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """两次新密码不一致 → Pydantic 层报 422。"""
    await _login_user(db_session, client)

    resp = await client.post(
        "/api/v1/auth/me/password",
        json={
            "old_password": "OrigPass123!",
            "new_password": "NewPass111!",
            "confirm_password": "NewPass222!",
        },
    )
    assert resp.status_code == 422


async def test_change_password_same_as_old_400(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """新密码与旧密码一致 → 400。"""
    await _login_user(db_session, client)

    resp = await client.post(
        "/api/v1/auth/me/password",
        json={
            "old_password": "OrigPass123!",
            "new_password": "OrigPass123!",
            "confirm_password": "OrigPass123!",
        },
    )
    assert resp.status_code == 400
    assert "不能与当前密码相同" in resp.json()["detail"]


async def test_change_password_success_updates_hash(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """正确改密 → 204 + DB 中 password_hash 已改 + password_changed_at 被写入。"""
    user = await _login_user(db_session, client)

    resp = await client.post(
        "/api/v1/auth/me/password",
        json={
            "old_password": "OrigPass123!",
            "new_password": "BrandNewPass2@",
            "confirm_password": "BrandNewPass2@",
        },
    )
    assert resp.status_code == 204

    # 从 DB 重新加载
    await db_session.refresh(user)
    assert verify_password("BrandNewPass2@", user.password_hash) is True
    assert verify_password("OrigPass123!", user.password_hash) is False
    assert user.password_changed_at is not None


async def test_change_password_weak_new_422(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """新密码过短 → 422。"""
    await _login_user(db_session, client)

    resp = await client.post(
        "/api/v1/auth/me/password",
        json={
            "old_password": "OrigPass123!",
            "new_password": "short",
            "confirm_password": "short",
        },
    )
    assert resp.status_code == 422


async def test_me_requires_login(client: AsyncClient) -> None:
    resp = await client.patch("/api/v1/auth/me", json={"real_name": "X"})
    assert resp.status_code == 401

    resp = await client.post(
        "/api/v1/auth/me/password",
        json={"old_password": "x", "new_password": "xxxxxxxx", "confirm_password": "xxxxxxxx"},
    )
    assert resp.status_code == 401
