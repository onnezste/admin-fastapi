"""账号锁定 + JWT 吊销 的集成测试。"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import TEST_PASSWORD, UserFactory, persist

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.security import create_access_token

# ---------- 账号失败锁定 ----------


async def test_repeated_wrong_password_locks_account(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """连续 5 次密码错后，第 6 次应返 429 + 锁定提示。"""
    user = await persist(db_session, UserFactory.build(username="to_be_locked"))
    assert user.username == "to_be_locked"

    # 5 次失败，每次都应是 401（凭据错），不是 429
    for _ in range(5):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": "to_be_locked", "password": "WrongPass1!"},
        )
        assert resp.status_code == 401

    # 第 6 次：账号已锁
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "to_be_locked", "password": TEST_PASSWORD},
    )
    assert resp.status_code == 429
    assert "锁定" in resp.text


async def test_successful_login_clears_failure_count(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """成功登录应清零失败计数，后续失败重新从 0 开始。"""
    await persist(db_session, UserFactory.build(username="clearable"))

    # 先错 3 次
    for _ in range(3):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": "clearable", "password": "nope"},
        )
        assert resp.status_code == 401
    # 成功登录应清零
    ok = await client.post(
        "/api/v1/auth/login",
        json={"username": "clearable", "password": TEST_PASSWORD},
    )
    assert ok.status_code == 200

    # 再次错 3 次应仍是 401，不应到阈值触发 429
    for _ in range(3):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": "clearable", "password": "nope"},
        )
        assert resp.status_code == 401


# ---------- JWT 黑名单 ----------


async def test_logout_revokes_access_token(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """登出后，同一个 access_token 再也不能访问受保护接口。"""
    user = await persist(db_session, UserFactory.build(username="revoke_target"))
    assert user.id is not None
    token = create_access_token(user.id)
    client.cookies[ACCESS_COOKIE_NAME] = token

    # 能正常访问
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200

    # 登出（Cookie 里带着 token，会被加进黑名单）
    await client.post("/api/v1/auth/logout")

    # 重放同一个 token 应被拒
    client.cookies[ACCESS_COOKIE_NAME] = token  # 登出时 delete_cookie 了，手动塞回来
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401
    assert "吊销" in resp.text
