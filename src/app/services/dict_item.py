"""DictItem 业务编排层。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dict_item import DictItem
from app.repositories import dict_item as item_repo
from app.repositories import dict_type as type_repo
from app.schemas.dict import DictItemCreate, DictItemUpdate


class DictItemServiceError(Exception):
    """DictItem 服务层异常基类。"""


class DictItemKeyTakenError(DictItemServiceError):
    def __init__(self, key: str) -> None:
        super().__init__(f"同类型内字典键 {key!r} 已被占用")


class DictItemNotFoundError(DictItemServiceError):
    def __init__(self, item_id: int) -> None:
        super().__init__(f"字典条目 {item_id} 不存在")


class DictTypeInvalidError(DictItemServiceError):
    def __init__(self, type_id: int) -> None:
        super().__init__(f"字典类型 {type_id} 不存在或已禁用")


async def create_item(
    session: AsyncSession,
    payload: DictItemCreate,
    *,
    operator_id: int | None = None,
) -> DictItem:
    # 校验类型存在
    dict_type = await type_repo.get_by_id(session, payload.type_id)
    if dict_type is None:
        raise DictTypeInvalidError(payload.type_id)
    # 校验同类型 key 唯一
    if await item_repo.key_exists_in_type(session, payload.type_id, payload.key):
        raise DictItemKeyTakenError(payload.key)

    item = DictItem(
        type_id=payload.type_id,
        key=payload.key,
        label=payload.label,
        description=payload.description,
        sort_order=payload.sort_order,
        status=payload.status,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(item)
    await session.flush()
    return item


async def update_item(
    session: AsyncSession,
    item_id: int,
    payload: DictItemUpdate,
    *,
    operator_id: int | None = None,
) -> DictItem:
    item = await item_repo.get_by_id(session, item_id)
    if item is None:
        raise DictItemNotFoundError(item_id)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(item, field, value)
    item.updated_by_id = operator_id
    session.add(item)
    await session.flush()
    return item


async def delete_item(
    session: AsyncSession,
    item_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    item = await item_repo.get_by_id(session, item_id)
    if item is None:
        raise DictItemNotFoundError(item_id)
    await item_repo.soft_delete(session, item)
    item.updated_by_id = operator_id
