"""/api/v1/menus/* 集成测试：树形操作 + 循环检测 + 绑定保护。"""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.security import create_access_token, hash_password
from app.models.menu import Menu, MenuType
from app.models.role import Role
from app.models.role_menu import RoleMenu
from app.models.user import User
from app.models.user_role import UserRole
from app.rbac import dispose_enforcer, get_enforcer, rebuild_policies_from_db


@pytest.fixture(autouse=True)
async def _reset_enforcer() -> AsyncIterator[None]:
    await dispose_enforcer()
    enf = await get_enforcer()
    enf.clear_policy()
    await enf.save_policy()
    yield
    await dispose_enforcer()


async def _make_menu_admin(db_session: AsyncSession) -> User:
    """造一个有 system:menu 权限的用户；用独特 code 避免跨测试冲突。"""
    admin = User(username="menu_admin_tester", password_hash=hash_password("x"))
    role = Role(code="menu-editor-tester", name="菜单管理员")
    perm = Menu(code="system:menu", name="菜单管理", type=MenuType.MENU)
    db_session.add_all([admin, role, perm])
    await db_session.flush()
    db_session.add_all(
        [
            UserRole(user_id=admin.id, role_id=role.id),  # type: ignore[arg-type]
            RoleMenu(role_id=role.id, menu_id=perm.id),  # type: ignore[arg-type]
        ]
    )
    await db_session.commit()
    await rebuild_policies_from_db(db_session)
    return admin


async def _login(client: AsyncClient, user_id: int) -> None:
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user_id)


async def test_create_menu_success(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/menus",
        json={"code": "test:module", "name": "测试模块", "type": 1},
    )
    assert resp.status_code == 201
    assert resp.json()["code"] == "test:module"


async def test_create_menu_duplicate_code_409(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    await client.post("/api/v1/menus", json={"code": "x:y", "name": "A"})
    resp = await client.post("/api/v1/menus", json={"code": "x:y", "name": "B"})
    assert resp.status_code == 409


async def test_create_menu_invalid_parent_400(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/menus",
        json={"code": "x:z", "name": "X", "parent_id": 99999999},
    )
    assert resp.status_code == 400


async def test_tree_endpoint_returns_nested(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """GET /menus/tree 应返回递归嵌套结构。"""
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    # 造父子链：parent → child
    parent_resp = await client.post(
        "/api/v1/menus",
        json={"code": "root", "name": "根", "type": 0},
    )
    parent_id = parent_resp.json()["id"]
    await client.post(
        "/api/v1/menus",
        json={"code": "root:child", "name": "子", "type": 1, "parent_id": parent_id},
    )

    resp = await client.get("/api/v1/menus/tree")
    assert resp.status_code == 200
    tree = resp.json()
    root_nodes = [n for n in tree if n["code"] == "root"]
    assert len(root_nodes) == 1
    assert len(root_nodes[0]["children"]) == 1
    assert root_nodes[0]["children"][0]["code"] == "root:child"


async def test_update_menu_cycle_detection(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """尝试把父节点设为自己的后代 → 400 循环错误。"""
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    grand = await client.post("/api/v1/menus", json={"code": "g", "name": "祖父", "type": 0})
    grand_id = grand.json()["id"]
    parent = await client.post(
        "/api/v1/menus",
        json={"code": "g:p", "name": "父", "type": 0, "parent_id": grand_id},
    )
    parent_id = parent.json()["id"]
    child = await client.post(
        "/api/v1/menus",
        json={"code": "g:p:c", "name": "子", "type": 1, "parent_id": parent_id},
    )
    child_id = child.json()["id"]

    # 尝试把祖父的 parent 设为它的孙子 → 循环
    resp = await client.patch(
        f"/api/v1/menus/{grand_id}",
        json={"parent_id": child_id},
    )
    assert resp.status_code == 400
    assert "循环" in resp.json()["detail"]


async def test_update_menu_self_parent_rejected(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """parent_id 设为自己 → 400。"""
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    created = await client.post("/api/v1/menus", json={"code": "self", "name": "自环", "type": 0})
    menu_id = created.json()["id"]

    resp = await client.patch(
        f"/api/v1/menus/{menu_id}",
        json={"parent_id": menu_id},
    )
    assert resp.status_code == 400


async def test_delete_menu_with_children_blocked(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """有子节点的菜单不允许删除 → 409。"""
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    parent = await client.post("/api/v1/menus", json={"code": "p1", "name": "父", "type": 0})
    parent_id = parent.json()["id"]
    await client.post(
        "/api/v1/menus",
        json={"code": "p1:c", "name": "子", "type": 1, "parent_id": parent_id},
    )

    resp = await client.delete(f"/api/v1/menus/{parent_id}")
    assert resp.status_code == 409
    assert "子节点" in resp.json()["detail"]


async def test_delete_menu_with_role_binding_blocked(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """被角色绑定的菜单不允许删除 → 409。"""
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    created = await client.post(
        "/api/v1/menus",
        json={"code": "bound", "name": "已绑定", "type": 1},
    )
    menu_id = created.json()["id"]

    # 直接在 DB 里加一条 role_menu 绑定（用既有的 menu-editor-tester 角色）
    role = (
        await db_session.execute(select(Role).where(Role.code == "menu-editor-tester"))
    ).scalar_one_or_none()
    assert role is not None
    db_session.add(RoleMenu(role_id=role.id, menu_id=menu_id))  # type: ignore[arg-type]
    await db_session.commit()

    resp = await client.delete(f"/api/v1/menus/{menu_id}")
    assert resp.status_code == 409
    assert "角色绑定" in resp.json()["detail"]


async def test_delete_leaf_menu_success(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """无子节点无绑定的菜单可软删 → 204。"""
    admin = await _make_menu_admin(db_session)
    await _login(client, admin.id or 0)

    created = await client.post("/api/v1/menus", json={"code": "leaf", "name": "叶", "type": 1})
    menu_id = created.json()["id"]

    resp = await client.delete(f"/api/v1/menus/{menu_id}")
    assert resp.status_code == 204

    resp = await client.get(f"/api/v1/menus/{menu_id}")
    assert resp.status_code == 404
