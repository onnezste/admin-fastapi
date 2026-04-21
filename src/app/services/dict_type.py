"""DictType 业务编排层。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dict_type import DictType
from app.repositories import dict_item as item_repo
from app.repositories import dict_type as type_repo
from app.schemas.dict import DictTypeCreate, DictTypeUpdate


class DictTypeServiceError(Exception):
    """DictType 服务层异常基类。"""


class DictTypeCodeTakenError(DictTypeServiceError):
    def __init__(self, code: str) -> None:
        super().__init__(f"字典类型 {code!r} 已被占用")


class DictTypeNotFoundError(DictTypeServiceError):
    def __init__(self, type_id: int) -> None:
        super().__init__(f"字典类型 {type_id} 不存在")


class DictTypeHasItemsError(DictTypeServiceError):
    def __init__(self, count: int) -> None:
        super().__init__(f"该类型下还有 {count} 个字典条目，请先清空再删除")


async def create_type(
    session: AsyncSession,
    payload: DictTypeCreate,
    *,
    operator_id: int | None = None,
) -> DictType:
    if await type_repo.code_exists(session, payload.code):
        raise DictTypeCodeTakenError(payload.code)
    dict_type = DictType(
        code=payload.code,
        name=payload.name,
        description=payload.description,
        sort_order=payload.sort_order,
        status=payload.status,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(dict_type)
    await session.flush()
    return dict_type


async def update_type(
    session: AsyncSession,
    type_id: int,
    payload: DictTypeUpdate,
    *,
    operator_id: int | None = None,
) -> DictType:
    dict_type = await type_repo.get_by_id(session, type_id)
    if dict_type is None:
        raise DictTypeNotFoundError(type_id)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(dict_type, field, value)
    dict_type.updated_by_id = operator_id
    session.add(dict_type)
    await session.flush()
    return dict_type


async def delete_type(
    session: AsyncSession,
    type_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    dict_type = await type_repo.get_by_id(session, type_id)
    if dict_type is None:
        raise DictTypeNotFoundError(type_id)
    item_count = await item_repo.count_by_type(session, type_id)
    if item_count > 0:
        raise DictTypeHasItemsError(item_count)
    await type_repo.soft_delete(session, dict_type)
    dict_type.updated_by_id = operator_id
