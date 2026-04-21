"""Dept 业务编排层。

关键业务规则：
- code 唯一；
- parent_id 必须指向合法且未软删的部门；
- 循环检测：不能把父节点设为自身或后代；
- 删除前需保证没有子部门（没有用户绑定的检查以后加，如果 User 表有 dept_id）。
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dept import Dept
from app.repositories import dept as dept_repo
from app.schemas.dept import DeptCreate, DeptUpdate


class DeptServiceError(Exception):
    """Dept 服务层异常基类。"""


class DeptCodeTakenError(DeptServiceError):
    def __init__(self, code: str) -> None:
        super().__init__(f"部门标识 {code!r} 已被占用")


class DeptNotFoundError(DeptServiceError):
    def __init__(self, dept_id: int) -> None:
        super().__init__(f"部门 {dept_id} 不存在")


class DeptParentInvalidError(DeptServiceError):
    def __init__(self, msg: str = "父部门非法") -> None:
        super().__init__(msg)


class DeptCycleError(DeptServiceError):
    def __init__(self) -> None:
        super().__init__("不能把部门的父节点设为自己或自己的子孙（会形成循环）")


class DeptHasChildrenError(DeptServiceError):
    def __init__(self, child_count: int) -> None:
        super().__init__(f"该部门下还有 {child_count} 个子部门，请先移除再删除")


async def create_dept(
    session: AsyncSession,
    payload: DeptCreate,
    *,
    operator_id: int | None = None,
) -> Dept:
    """创建部门。"""
    if await dept_repo.code_exists(session, payload.code):
        raise DeptCodeTakenError(payload.code)
    if payload.parent_id is not None:
        parent = await dept_repo.get_by_id(session, payload.parent_id)
        if parent is None:
            raise DeptParentInvalidError(f"父部门 {payload.parent_id} 不存在")

    dept = Dept(
        code=payload.code,
        name=payload.name,
        parent_id=payload.parent_id,
        leader_user_id=payload.leader_user_id,
        phone=payload.phone,
        email=payload.email,
        sort_order=payload.sort_order,
        status=payload.status,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(dept)
    await session.flush()
    return dept


async def update_dept(
    session: AsyncSession,
    dept_id: int,
    payload: DeptUpdate,
    *,
    operator_id: int | None = None,
) -> Dept:
    dept = await dept_repo.get_by_id(session, dept_id)
    if dept is None:
        raise DeptNotFoundError(dept_id)

    updates = payload.model_dump(exclude_unset=True)

    # parent_id 特殊处理
    if "parent_id" in updates:
        new_parent_id = updates["parent_id"]
        if new_parent_id == 0:
            updates["parent_id"] = None
        elif new_parent_id is not None:
            if new_parent_id == dept_id:
                raise DeptCycleError
            parent = await dept_repo.get_by_id(session, new_parent_id)
            if parent is None:
                raise DeptParentInvalidError(f"父部门 {new_parent_id} 不存在")
            if await _is_descendant(session, ancestor_id=dept_id, node_id=new_parent_id):
                raise DeptCycleError

    for field, value in updates.items():
        setattr(dept, field, value)
    dept.updated_by_id = operator_id

    session.add(dept)
    await session.flush()
    return dept


async def delete_dept(
    session: AsyncSession,
    dept_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    dept = await dept_repo.get_by_id(session, dept_id)
    if dept is None:
        raise DeptNotFoundError(dept_id)

    children = await dept_repo.count_children(session, dept_id)
    if children > 0:
        raise DeptHasChildrenError(children)

    await dept_repo.soft_delete(session, dept)
    dept.updated_by_id = operator_id


async def _is_descendant(session: AsyncSession, *, ancestor_id: int, node_id: int) -> bool:
    """判断 node_id 是否是 ancestor_id 的后代。"""
    all_depts = await dept_repo.list_all(session)
    id_to_parent: dict[int, int | None] = {d.id: d.parent_id for d in all_depts if d.id is not None}

    current: int | None = node_id
    visited: set[int] = set()
    while current is not None and current not in visited:
        if current == ancestor_id:
            return True
        visited.add(current)
        current = id_to_parent.get(current)
    return False


def build_flat_indented(depts: list[Dept]) -> list[tuple[Dept, int]]:
    """前序遍历 + 深度列表。"""
    by_parent: dict[int | None, list[Dept]] = {}
    for d in depts:
        by_parent.setdefault(d.parent_id, []).append(d)

    result: list[tuple[Dept, int]] = []

    def walk(parent_id: int | None, depth: int) -> None:
        for d in by_parent.get(parent_id, []):
            result.append((d, depth))
            if d.id is not None:
                walk(d.id, depth + 1)

    walk(None, 0)
    return result
