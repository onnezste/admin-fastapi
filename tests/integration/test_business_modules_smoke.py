"""业务模块 smoke 测试：位置 / 职级 / 配置 / 公告 / 字典 的基础 CRUD。

这些模块结构镜像 user/role，业务规则简单。写覆盖面广的"点到即止"测试：
每个模块跑一遍 create → list → delete，确保挂接正确、门禁正确。
"""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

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


async def _make_admin_with_perms(
    db_session: AsyncSession,
    perm_codes: list[str],
) -> User:
    """造一个有多个权限的测试用户，一次性覆盖全部被测模块。"""
    admin = User(username="smoke_admin", password_hash=hash_password("x"))
    role = Role(code="smoke-role", name="冒烟测试角色")
    db_session.add_all([admin, role])
    await db_session.flush()

    db_session.add(UserRole(user_id=admin.id, role_id=role.id))  # type: ignore[arg-type]
    for code in perm_codes:
        menu = Menu(code=code, name=code, type=MenuType.MENU)
        db_session.add(menu)
        await db_session.flush()
        db_session.add(RoleMenu(role_id=role.id, menu_id=menu.id))  # type: ignore[arg-type]

    await db_session.commit()
    await rebuild_policies_from_db(db_session)
    return admin


async def _login(client: AsyncClient, user_id: int) -> None:
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user_id)


async def test_positions_smoke(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perms(db_session, ["system:position"])
    await _login(client, admin.id or 0)

    resp = await client.post("/api/v1/positions", json={"code": "cto", "name": "技术总监"})
    assert resp.status_code == 201
    pos_id = resp.json()["id"]

    resp = await client.get("/api/v1/positions")
    assert resp.status_code == 200
    assert any(p["code"] == "cto" for p in resp.json()["items"])

    resp = await client.delete(f"/api/v1/positions/{pos_id}")
    assert resp.status_code == 204


async def test_levels_smoke(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perms(db_session, ["system:level"])
    await _login(client, admin.id or 0)

    resp = await client.post("/api/v1/levels", json={"code": "P5", "name": "高级工程师"})
    assert resp.status_code == 201
    lv_id = resp.json()["id"]

    resp = await client.get("/api/v1/levels")
    assert resp.status_code == 200
    assert any(lv["code"] == "P5" for lv in resp.json()["items"])

    resp = await client.delete(f"/api/v1/levels/{lv_id}")
    assert resp.status_code == 204


async def test_configs_smoke(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perms(db_session, ["system:config"])
    await _login(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/configs",
        json={"key": "site.name", "name": "站点名称", "value": "Admin后台"},
    )
    assert resp.status_code == 201
    cfg_id = resp.json()["id"]

    # 按 group_name 过滤
    resp = await client.get("/api/v1/configs?group_name=default")
    assert resp.status_code == 200

    resp = await client.delete(f"/api/v1/configs/{cfg_id}")
    assert resp.status_code == 204


async def test_notices_smoke(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perms(db_session, ["system:notice"])
    await _login(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/notices",
        json={"title": "测试公告", "content": "# Hello", "status": 1},
    )
    assert resp.status_code == 201
    notice_id = resp.json()["id"]

    resp = await client.get(f"/api/v1/notices/{notice_id}")
    assert resp.status_code == 200
    assert resp.json()["title"] == "测试公告"

    resp = await client.delete(f"/api/v1/notices/{notice_id}")
    assert resp.status_code == 204


async def test_dicts_smoke(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """DictType + DictItem 一起打一遍流程。"""
    admin = await _make_admin_with_perms(db_session, ["system:dict"])
    await _login(client, admin.id or 0)

    # 建类型
    resp = await client.post(
        "/api/v1/dicts/types",
        json={"code": "order-status", "name": "订单状态"},
    )
    assert resp.status_code == 201
    type_id = resp.json()["id"]

    # 建两个条目
    for key, label in [("pending", "待付款"), ("paid", "已付款")]:
        resp = await client.post(
            "/api/v1/dicts/items",
            json={"type_id": type_id, "key": key, "label": label},
        )
        assert resp.status_code == 201

    # 查条目列表
    resp = await client.get(f"/api/v1/dicts/types/{type_id}/items")
    assert resp.status_code == 200
    assert len(resp.json()) == 2

    # 同类型同 key 再次创建 → 409
    resp = await client.post(
        "/api/v1/dicts/items",
        json={"type_id": type_id, "key": "pending", "label": "重复"},
    )
    assert resp.status_code == 409

    # 删类型（有条目）→ 409
    resp = await client.delete(f"/api/v1/dicts/types/{type_id}")
    assert resp.status_code == 409
