"""api/deps.py 集成测试。

构造一个挂了 get_current_user + require_perm 的临时 FastAPI app，用 httpx
模拟各种带/不带 cookie 的请求，验证 401/403/200 行为正确。
"""

from collections.abc import AsyncIterator

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ACCESS_COOKIE_NAME, CurrentUser, get_current_user, require_perm
from app.core.security import create_access_token, create_refresh_token
from app.models.menu import Menu, MenuType
from app.models.role import Role
from app.models.role_menu import RoleMenu
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.rbac import dispose_enforcer, get_enforcer, rebuild_policies_from_db


def _build_test_app() -> FastAPI:
    """临时 app：两条路由分别挂 get_current_user 与 require_perm 依赖。"""
    app = FastAPI()

    @app.get("/me")
    async def me(user: CurrentUser) -> dict[str, int | str]:
        assert user.id is not None
        return {"id": user.id, "username": user.username}

    @app.get(
        "/users",
        dependencies=[Depends(require_perm("system:user:list"))],
    )
    async def list_users() -> dict[str, bool]:
        return {"ok": True}

    return app


@pytest.fixture(autouse=True)
async def _reset_enforcer() -> AsyncIterator[None]:
    """每个用例前后重置 enforcer 单例。"""
    await dispose_enforcer()
    enf = await get_enforcer()
    enf.clear_policy()
    await enf.save_policy()
    yield
    await dispose_enforcer()


@pytest.fixture
async def http_client() -> AsyncIterator[AsyncClient]:
    """httpx 客户端，直连临时 ASGI app。"""
    transport = ASGITransport(app=_build_test_app())
    async with AsyncClient(transport=transport, base_url="http://t") as ac:
        yield ac


async def test_no_token_returns_401(http_client: AsyncClient) -> None:
    """无 Cookie 无 Authorization 头 → 401。"""
    resp = await http_client.get("/me")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "未登录"


async def test_invalid_token_returns_401(http_client: AsyncClient) -> None:
    """token 乱填 → 401 凭证无效。"""
    http_client.cookies.set(ACCESS_COOKIE_NAME, "not-a-jwt")
    resp = await http_client.get("/me")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "凭证无效"


async def test_refresh_token_rejected_on_protected_endpoint(http_client: AsyncClient) -> None:
    """refresh token 虽合法但类型不对 → 401。"""
    http_client.cookies.set(ACCESS_COOKIE_NAME, create_refresh_token(1))
    resp = await http_client.get("/me")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "token 类型错误"


async def test_valid_token_but_user_missing(http_client: AsyncClient) -> None:
    """sub 指向不存在的用户 → 401。"""
    http_client.cookies.set(ACCESS_COOKIE_NAME, create_access_token(99_999_999))
    resp = await http_client.get("/me")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "用户不存在"


async def test_valid_token_but_user_disabled(
    http_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """用户状态非 ACTIVE → 401 停用/锁定。"""
    user = User(username="blocked", password_hash="x", status=UserStatus.DISABLED)
    db_session.add(user)
    await db_session.commit()
    http_client.cookies.set(ACCESS_COOKIE_NAME, create_access_token(user.id or 0))

    resp = await http_client.get("/me")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "用户已停用或锁定"


async def test_valid_active_user_returns_200(
    http_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """合法 access token + ACTIVE 用户 → 200 + 正确 id/username。"""
    user = User(username="alice", password_hash="x")
    db_session.add(user)
    await db_session.commit()
    http_client.cookies.set(ACCESS_COOKIE_NAME, create_access_token(user.id or 0))

    resp = await http_client.get("/me")
    assert resp.status_code == 200
    assert resp.json() == {"id": user.id, "username": "alice"}


async def test_require_perm_denies_without_permission(
    http_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """用户登录了但没权限 → 403。"""
    user = User(username="peon", password_hash="x")
    db_session.add(user)
    await db_session.commit()
    http_client.cookies.set(ACCESS_COOKIE_NAME, create_access_token(user.id or 0))

    resp = await http_client.get("/users")
    assert resp.status_code == 403
    assert "无权限访问" in resp.json()["detail"]


async def test_require_perm_allows_with_permission(
    http_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """用户 → 角色 → 权限链通畅 → 200。"""
    user = User(username="lister", password_hash="x")
    role = Role(code="viewer", name="浏览者")
    menu = Menu(code="system:user:list", name="用户列表", type=MenuType.MENU)
    db_session.add_all([user, role, menu])
    await db_session.flush()
    db_session.add_all(
        [
            UserRole(user_id=user.id, role_id=role.id),  # type: ignore[arg-type]
            RoleMenu(role_id=role.id, menu_id=menu.id),  # type: ignore[arg-type]
        ]
    )
    await db_session.commit()

    await rebuild_policies_from_db(db_session)
    http_client.cookies.set(ACCESS_COOKIE_NAME, create_access_token(user.id or 0))

    resp = await http_client.get("/users")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


async def test_authorization_bearer_header_fallback(
    http_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """无 Cookie 但带 Bearer 头也可以通过鉴权。"""
    user = User(username="apiuser", password_hash="x")
    db_session.add(user)
    await db_session.commit()
    token = create_access_token(user.id or 0)

    resp = await http_client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200


# 让 mypy 知道 get_current_user 是被引用的（仅导入做依赖声明，无直接调用）
_ = get_current_user
