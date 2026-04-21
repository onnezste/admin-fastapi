"""/api/v1/auth/* 端点集成测试。

验证：登录成功下发 Cookie + 返回 token，登录失败 401/403，
登出清 Cookie，/me 在登录后返回正确档案。
"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME
from app.core.security import hash_password
from app.models.user import User, UserStatus


async def _seed_user(
    db_session: AsyncSession,
    *,
    username: str = "alice",
    password: str = "Str0ng-P@ss",
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    """写一个 User 进 DB 并 commit 出去；返回含 id 的实例。"""
    user = User(
        username=username,
        password_hash=hash_password(password),
        status=status,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def test_login_success_sets_cookies_and_returns_tokens(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """正确凭据 → 200 + 两个 HttpOnly cookie + JSON 带 tokens。"""
    await _seed_user(db_session)

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "Str0ng-P@ss"},
    )
    assert resp.status_code == 200

    body = resp.json()
    assert body["token_type"] == "Bearer"
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["expires_in"] == 15 * 60

    # httpx 把 Set-Cookie 解到 client.cookies；验证两个关键 cookie
    assert ACCESS_COOKIE_NAME in resp.cookies
    assert REFRESH_COOKIE_NAME in resp.cookies


async def test_login_wrong_password_returns_401(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """密码错 → 401 统一错误文案，不透露用户是否存在。"""
    await _seed_user(db_session)

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "wrong"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "用户名或密码错误"


async def test_login_nonexistent_user_returns_same_401(
    client: AsyncClient,
) -> None:
    """用户不存在也用相同文案 → 防枚举。"""
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "ghost", "password": "anything"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "用户名或密码错误"


async def test_login_inactive_account_returns_403(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """账号状态非 ACTIVE → 403 账号已停用或锁定。"""
    await _seed_user(db_session, status=UserStatus.DISABLED)

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "Str0ng-P@ss"},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == "账号已停用或锁定"


async def test_login_validation_fails_on_short_username(client: AsyncClient) -> None:
    """用户名长度不合法 → 422 校验错误。"""
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "ab", "password": "x"},
    )
    assert resp.status_code == 422


async def test_logout_clears_cookies(client: AsyncClient) -> None:
    """/logout 不管有没有登录，都会返回 200 并清 cookie。"""
    # 手动塞两个假 cookie 模拟登录态
    client.cookies.set(ACCESS_COOKIE_NAME, "x", domain="test")
    client.cookies.set(REFRESH_COOKIE_NAME, "y", domain="test", path="/api/v1/auth")

    resp = await client.post("/api/v1/auth/logout")
    assert resp.status_code == 200
    assert resp.json() == {"detail": "已登出"}

    # 响应应带 Max-Age=0 或 expires=过去时间的 Set-Cookie
    set_cookie_headers = resp.headers.get_list("set-cookie")
    assert any(ACCESS_COOKIE_NAME in h for h in set_cookie_headers)
    assert any(REFRESH_COOKIE_NAME in h for h in set_cookie_headers)


async def test_me_requires_login(client: AsyncClient) -> None:
    """未登录访问 /me → 401。"""
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401


async def test_me_returns_profile_after_login(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """登录后立即调 /me 应返回完整档案。"""
    user = await _seed_user(db_session)
    # user.real_name / nickname 默认为 None，这里设置一下便于断言
    user.real_name = "爱丽丝"
    user.nickname = "Ally"
    db_session.add(user)
    await db_session.commit()

    # 先登录拿 cookie
    await client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "Str0ng-P@ss"},
    )

    # 再访问受保护端点
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == user.id
    assert body["username"] == "alice"
    assert body["real_name"] == "爱丽丝"
    assert body["nickname"] == "Ally"


async def test_login_updates_last_login_audit_fields(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """成功登录后，last_login_at 应被写入（last_login_ip 在测试 client 里通常是 None）。"""
    user = await _seed_user(db_session)
    assert user.last_login_at is None

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "Str0ng-P@ss"},
    )
    assert resp.status_code == 200

    await db_session.refresh(user)
    assert user.last_login_at is not None
