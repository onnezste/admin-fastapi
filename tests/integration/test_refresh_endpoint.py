"""/api/v1/auth/refresh 集成测试：token rotation 与拒绝场景。"""

from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME
from app.core.config import get_settings
from app.core.security import create_access_token, create_refresh_token, hash_password
from app.models.user import User, UserStatus


async def _seed_user(
    db_session: AsyncSession,
    *,
    username: str = "refresh_tester",
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    user = User(username=username, password_hash=hash_password("x"), status=status)
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def test_refresh_without_token_returns_401(client: AsyncClient) -> None:
    resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 401
    assert "缺少" in resp.json()["detail"]


async def test_refresh_with_access_token_rejected(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """拿 access token 当 refresh 用 → 401 类型错。"""
    user = await _seed_user(db_session, username="rt_access_as_refresh")
    client.cookies[REFRESH_COOKIE_NAME] = create_access_token(user.id or 0)

    resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 401
    assert "token 类型错误" in resp.json()["detail"]


async def test_refresh_with_malformed_token_401(client: AsyncClient) -> None:
    client.cookies[REFRESH_COOKIE_NAME] = "not-a-jwt"
    resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 401


async def test_refresh_with_expired_token_401(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """手动签一个已过期的 refresh token → 401。"""
    user = await _seed_user(db_session, username="rt_expired")
    settings = get_settings()
    past = datetime.now(UTC) - timedelta(hours=1)
    expired = jwt.encode(
        {
            "sub": str(user.id),
            "type": "refresh",
            "jti": "x",
            "iat": past - timedelta(days=1),
            "exp": past,
        },
        settings.app_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    client.cookies[REFRESH_COOKIE_NAME] = expired
    resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 401


async def test_refresh_user_disabled_401(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """refresh 时用户已停用 → 401。"""
    user = await _seed_user(db_session, username="rt_disabled", status=UserStatus.DISABLED)
    client.cookies[REFRESH_COOKIE_NAME] = create_refresh_token(user.id or 0)

    resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 401
    assert "停用" in resp.json()["detail"]


async def test_refresh_nonexistent_user_401(client: AsyncClient) -> None:
    """token 签名合法但 user 不存在 → 401。"""
    client.cookies[REFRESH_COOKIE_NAME] = create_refresh_token(99_999_999)
    resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 401
    assert "不存在" in resp.json()["detail"]


async def test_refresh_success_returns_new_pair_and_rotates(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """合法 refresh → 200 + 新 access + 新 refresh（与旧不同）+ 新 cookie。"""
    user = await _seed_user(db_session, username="rt_success")
    old_refresh = create_refresh_token(user.id or 0)
    client.cookies[REFRESH_COOKIE_NAME] = old_refresh

    resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 200
    body = resp.json()

    assert body["token_type"] == "Bearer"
    assert body["access_token"]
    assert body["refresh_token"]
    # rotation：新 refresh 与旧不同
    assert body["refresh_token"] != old_refresh

    # 新 cookie 也下发了
    assert ACCESS_COOKIE_NAME in resp.cookies
    assert REFRESH_COOKIE_NAME in resp.cookies


async def test_refresh_via_bearer_header(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """无 Cookie 场景，用 Authorization Bearer 头也能 refresh。"""
    user = await _seed_user(db_session, username="rt_bearer")
    refresh = create_refresh_token(user.id or 0)

    resp = await client.post(
        "/api/v1/auth/refresh",
        headers={"Authorization": f"Bearer {refresh}"},
    )
    assert resp.status_code == 200
    assert resp.json()["access_token"]
