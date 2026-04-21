"""403 / 404 优雅错误页测试。"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import UserFactory, persist

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.security import create_access_token

# ---------- 404 ----------


async def test_client_404_renders_html(client: AsyncClient) -> None:
    """C 端找不到路由应渲染带布局的 HTML。"""
    resp = await client.get("/a-path-that-does-not-exist")
    assert resp.status_code == 404
    assert "text/html" in resp.headers.get("content-type", "")
    assert "404" in resp.text
    assert "页面不存在" in resp.text


async def test_admin_404_renders_html(client: AsyncClient) -> None:
    """/admin 下的未知路由渲染 admin 错误页。"""
    resp = await client.get("/admin/does-not-exist")
    assert resp.status_code == 404
    assert "text/html" in resp.headers.get("content-type", "")
    assert "返回仪表盘" in resp.text


async def test_api_404_returns_json(client: AsyncClient) -> None:
    """/api 下 404 仍然返 JSON，不返 HTML。"""
    resp = await client.get("/api/v1/not-a-real-endpoint")
    assert resp.status_code == 404
    assert "application/json" in resp.headers.get("content-type", "")
    assert resp.json() == {"detail": "Not Found"}


# ---------- 403 ----------


async def test_admin_403_renders_html(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """登录了但没权限时返渲染的 403 页（不再是 JSON）。"""
    # 建一个没有任何角色 / 权限的普通 user
    user = await persist(db_session, UserFactory.build(username="no_perm_user"))
    assert user.id is not None
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user.id)

    resp = await client.get("/admin/roles")
    assert resp.status_code == 403
    assert "text/html" in resp.headers.get("content-type", "")
    assert "无权访问" in resp.text
    assert "system:role" in resp.text


async def test_api_403_returns_json(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """/api 下 403 仍然 JSON。"""
    user = await persist(db_session, UserFactory.build(username="no_perm_api"))
    assert user.id is not None
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user.id)

    resp = await client.get("/api/v1/users")
    assert resp.status_code == 403
    assert "application/json" in resp.headers.get("content-type", "")
    assert "detail" in resp.json()
