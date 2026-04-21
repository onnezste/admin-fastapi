"""Menu 业务编排层。

关键业务规则：
- code 唯一；创建后不可修改；
- parent_id 必须指向合法菜单或为 None；
- 不允许把节点的父设置为自己或自己的子孙（防循环）；
- 删除时若有子节点或角色绑定，拒绝；
- 类型约束：button 类型必须有 parent，且自身通常 visible=False。
"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import select

from app.models.menu import Menu, MenuType
from app.models.role_menu import RoleMenu
from app.repositories import menu as menu_repo
from app.schemas.menu import MenuCreate, MenuTreeNode, MenuUpdate


class MenuServiceError(Exception):
    """Menu 服务层异常基类。"""


class MenuCodeTakenError(MenuServiceError):
    def __init__(self, code: str) -> None:
        super().__init__(f"菜单标识 {code!r} 已被占用")


class MenuNotFoundError(MenuServiceError):
    def __init__(self, menu_id: int) -> None:
        super().__init__(f"菜单 {menu_id} 不存在")


class MenuParentInvalidError(MenuServiceError):
    def __init__(self, msg: str = "父节点非法") -> None:
        super().__init__(msg)


class MenuCycleError(MenuServiceError):
    def __init__(self) -> None:
        super().__init__("不能把菜单的父节点设为自己或自己的子孙（会形成循环）")


class MenuHasChildrenError(MenuServiceError):
    def __init__(self, child_count: int) -> None:
        super().__init__(f"该节点下还有 {child_count} 个子节点，请先移除再删除")


class MenuInUseError(MenuServiceError):
    def __init__(self, binding_count: int) -> None:
        super().__init__(f"该菜单被 {binding_count} 个角色绑定，请先解绑再删除")


async def create_menu(
    session: AsyncSession,
    payload: MenuCreate,
    *,
    operator_id: int | None = None,
) -> Menu:
    """创建菜单；code 唯一 + parent_id 有效性校验后入库。"""
    if await menu_repo.code_exists(session, payload.code):
        raise MenuCodeTakenError(payload.code)
    if payload.parent_id is not None:
        parent = await menu_repo.get_by_id(session, payload.parent_id)
        if parent is None:
            raise MenuParentInvalidError(f"父节点 {payload.parent_id} 不存在")

    menu = Menu(
        code=payload.code,
        name=payload.name,
        type=payload.type,
        parent_id=payload.parent_id,
        path=payload.path,
        component=payload.component,
        icon=payload.icon,
        sort_order=payload.sort_order,
        visible=payload.visible,
        status=payload.status,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(menu)
    await session.flush()
    return menu


async def update_menu(
    session: AsyncSession,
    menu_id: int,
    payload: MenuUpdate,
    *,
    operator_id: int | None = None,
) -> Menu:
    """更新菜单字段。parent_id 变更需做循环检测。"""
    menu = await menu_repo.get_by_id(session, menu_id)
    if menu is None:
        raise MenuNotFoundError(menu_id)

    updates = payload.model_dump(exclude_unset=True)

    # parent_id 特殊处理：0 表示改为根；非 None 时做循环检测
    if "parent_id" in updates:
        new_parent_id = updates["parent_id"]
        if new_parent_id == 0:
            updates["parent_id"] = None
        elif new_parent_id is not None:
            if new_parent_id == menu_id:
                raise MenuCycleError
            parent = await menu_repo.get_by_id(session, new_parent_id)
            if parent is None:
                raise MenuParentInvalidError(f"父节点 {new_parent_id} 不存在")
            # 检查新父是否是当前节点的后代
            if await _is_descendant(session, ancestor_id=menu_id, node_id=new_parent_id):
                raise MenuCycleError

    for field, value in updates.items():
        setattr(menu, field, value)
    menu.updated_by_id = operator_id

    session.add(menu)
    await session.flush()
    return menu


async def delete_menu(
    session: AsyncSession,
    menu_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    """软删菜单。子节点或角色绑定存在时拒绝。"""
    menu = await menu_repo.get_by_id(session, menu_id)
    if menu is None:
        raise MenuNotFoundError(menu_id)

    children = await menu_repo.count_children(session, menu_id)
    if children > 0:
        raise MenuHasChildrenError(children)

    bindings = await _count_role_bindings(session, menu_id)
    if bindings > 0:
        raise MenuInUseError(bindings)

    await menu_repo.soft_delete(session, menu)
    menu.updated_by_id = operator_id


# ---------- 辅助 ----------


async def _count_role_bindings(session: AsyncSession, menu_id: int) -> int:
    stmt = select(func.count()).select_from(RoleMenu).where(RoleMenu.menu_id == menu_id)
    return (await session.execute(stmt)).scalar_one()


async def _is_descendant(
    session: AsyncSession,
    *,
    ancestor_id: int,
    node_id: int,
) -> bool:
    """判断 node_id 是否是 ancestor_id 的后代（递归沿 parent_id 上溯）。

    走 Python 端循环而非 WITH RECURSIVE，图不大时更简单；
    未来节点数多了再改成 PG CTE。
    """
    # 拉全量菜单（少数场景，性能无忧）
    all_menus = await menu_repo.list_all(session)
    id_to_parent: dict[int, int | None] = {m.id: m.parent_id for m in all_menus if m.id is not None}

    # 从 node_id 沿 parent_id 往上爬，遇到 ancestor_id 即为真
    current: int | None = node_id
    visited: set[int] = set()
    while current is not None and current not in visited:
        if current == ancestor_id:
            return True
        visited.add(current)
        current = id_to_parent.get(current)
    return False


@dataclass
class _TreeBuildContext:
    by_parent: dict[int | None, list[Menu]]

    def build(self, parent_id: int | None) -> list[MenuTreeNode]:
        nodes: list[MenuTreeNode] = []
        for m in self.by_parent.get(parent_id, []):
            node = MenuTreeNode.model_validate(m)
            node.children = self.build(m.id)
            nodes.append(node)
        return nodes


def build_tree(menus: list[Menu]) -> list[MenuTreeNode]:
    """把扁平列表拼成 MenuTreeNode 森林。"""
    by_parent: dict[int | None, list[Menu]] = {}
    for m in menus:
        by_parent.setdefault(m.parent_id, []).append(m)
    return _TreeBuildContext(by_parent).build(None)


def build_flat_indented(menus: list[Menu]) -> list[tuple[Menu, int]]:
    """返回 (menu, depth) 的扁平列表，按前序遍历排序；给模板渲染用。"""
    by_parent: dict[int | None, list[Menu]] = {}
    for m in menus:
        by_parent.setdefault(m.parent_id, []).append(m)

    result: list[tuple[Menu, int]] = []

    def walk(parent_id: int | None, depth: int) -> None:
        for m in by_parent.get(parent_id, []):
            result.append((m, depth))
            if m.id is not None:
                walk(m.id, depth + 1)

    walk(None, 0)
    return result


__all__ = [
    "MenuCodeTakenError",
    "MenuCycleError",
    "MenuHasChildrenError",
    "MenuInUseError",
    "MenuNotFoundError",
    "MenuParentInvalidError",
    "MenuServiceError",
    "MenuType",
    "build_flat_indented",
    "build_tree",
    "create_menu",
    "delete_menu",
    "update_menu",
]
