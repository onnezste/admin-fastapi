"""安全头 + CSRF 保护的冒烟测试。"""

from httpx import ASGITransport, AsyncClient

from app.main import create_app


async def test_security_headers_applied(client: AsyncClient) -> None:
    """首页响应带上所有标配安全头。"""
    resp = await client.get("/")
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "Permissions-Policy" in resp.headers
    assert "Content-Security-Policy" in resp.headers


async def test_csrf_cookie_issued_on_first_get() -> None:
    """首次 GET 页面应下发 csrftoken cookie（不走 fixture 拿纯净状态）。"""
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/")
        assert resp.status_code == 200
        assert "csrftoken" in resp.cookies


async def test_csrf_post_without_token_rejected() -> None:
    """无 Cookie 也无 header 的 POST 应被 403。"""
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.post(
            "/login",
            data={"login": "x", "password": "y"},
        )
        assert resp.status_code == 403
        assert "CSRF" in resp.text


async def test_csrf_post_with_mismatched_token_rejected() -> None:
    """Cookie 和 header 不一致应被 403。"""
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 先拿 cookie
        await ac.get("/")
        resp = await ac.post(
            "/login",
            data={"login": "x", "password": "y"},
            headers={"X-CSRF-Token": "wrong-value"},
        )
        assert resp.status_code == 403


async def test_csrf_exempt_on_api_routes(client: AsyncClient) -> None:
    """/api/* 路由豁免；即便没 token 也不应 403（会失败的话也应是 401/422）。"""
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "ghost", "password": "wrong"},
    )
    assert resp.status_code != 403
