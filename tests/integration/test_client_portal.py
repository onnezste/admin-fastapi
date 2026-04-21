"""C 端 portal 冒烟测试：匿名首页 / 注册 / 登录 / 登出 / 会员中心。"""

from httpx import AsyncClient

from app.services import verification_code


async def _issue_code_for(email: str) -> str:
    """测试辅助：直接往 Redis 塞一条注册验证码，跳过邮件发送。"""
    return await verification_code.issue_code("register", email)


async def test_index_anonymous_shows_login_cta(client: AsyncClient) -> None:
    """未登录首页应有 CTA：登录 / 注册链接。"""
    resp = await client.get("/")
    assert resp.status_code == 200
    assert "立即登录" in resp.text
    assert "免费注册" in resp.text


async def test_register_then_login_flow(client: AsyncClient) -> None:
    """注册 → 自动发 Cookie 登录 → 首页变成已登录态。"""
    email = "alice_flow@example.com"
    code = await _issue_code_for(email)
    resp = await client.post(
        "/register",
        data={
            "email": email,
            "code": code,
            "username": "alice_flow",
            "password": "StrongPass1!",
            "confirm_password": "StrongPass1!",
            "nickname": "Alice",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == "/"
    assert "member_access_token" in resp.cookies

    home = await client.get("/")
    assert home.status_code == 200
    assert "欢迎回来" in home.text
    assert "Alice" in home.text


async def test_register_password_mismatch_rerenders_with_error(client: AsyncClient) -> None:
    """两次密码不一致不应通过。"""
    email = "bob_mismatch@example.com"
    code = await _issue_code_for(email)
    resp = await client.post(
        "/register",
        data={
            "email": email,
            "code": code,
            "username": "bob_mismatch",
            "password": "StrongPass1!",
            "confirm_password": "DifferentPass2@",
        },
    )
    assert resp.status_code == 400
    assert "两次密码不一致" in resp.text


async def test_register_invalid_code_rejected(client: AsyncClient) -> None:
    """错误验证码应被拒绝，不得创建账号。"""
    resp = await client.post(
        "/register",
        data={
            "email": "nocode@example.com",
            "code": "000000",
            "username": "no_code",
            "password": "StrongPass1!",
            "confirm_password": "StrongPass1!",
        },
    )
    assert resp.status_code == 400
    assert "验证码" in resp.text


async def test_login_wrong_password_shows_error(client: AsyncClient) -> None:
    """先注册，再用错误密码登录应返 401 + 错误提示。"""
    email = "carol_login@example.com"
    code = await _issue_code_for(email)
    await client.post(
        "/register",
        data={
            "email": email,
            "code": code,
            "username": "carol_login",
            "password": "StrongPass1!",
            "confirm_password": "StrongPass1!",
        },
        follow_redirects=False,
    )
    # 拿新会话（不带注册后的 Cookie）
    raw_login = await client.post(
        "/login",
        data={"login": "carol_login", "password": "WrongPass9@"},
        cookies={},  # 清空 Cookie 模拟匿名客户端
    )
    assert raw_login.status_code == 401
    assert "账号或密码错误" in raw_login.text


async def test_me_requires_login_redirects_to_login(client: AsyncClient) -> None:
    """未登录访问 /me 应 302 到 /login?next=/me。"""
    client.cookies.clear()
    resp = await client.get("/me", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("/login")
    assert "next=/me" in resp.headers["location"]


async def test_logout_clears_cookie(client: AsyncClient) -> None:
    """登录后 POST /logout 应清 Cookie + 跳首页。"""
    email = "dan_logout@example.com"
    code = await _issue_code_for(email)
    await client.post(
        "/register",
        data={
            "email": email,
            "code": code,
            "username": "dan_logout",
            "password": "StrongPass1!",
            "confirm_password": "StrongPass1!",
        },
        follow_redirects=False,
    )
    resp = await client.post("/logout", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == "/"
    # Cookie 被设置为空值 + expires 过去，httpx 会从 jar 里移除
    assert "member_access_token" not in client.cookies
