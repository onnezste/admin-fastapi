"""Position 业务编排层。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.position import Position
from app.repositories import position as position_repo
from app.schemas.position import PositionCreate, PositionUpdate


class PositionServiceError(Exception):
    """Position 服务层异常基类。"""


class PositionCodeTakenError(PositionServiceError):
    def __init__(self, code: str) -> None:
        super().__init__(f"岗位标识 {code!r} 已被占用")


class PositionNotFoundError(PositionServiceError):
    def __init__(self, position_id: int) -> None:
        super().__init__(f"岗位 {position_id} 不存在")


async def create_position(
    session: AsyncSession,
    payload: PositionCreate,
    *,
    operator_id: int | None = None,
) -> Position:
    if await position_repo.code_exists(session, payload.code):
        raise PositionCodeTakenError(payload.code)
    position = Position(
        code=payload.code,
        name=payload.name,
        description=payload.description,
        sort_order=payload.sort_order,
        status=payload.status,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(position)
    await session.flush()
    return position


async def update_position(
    session: AsyncSession,
    position_id: int,
    payload: PositionUpdate,
    *,
    operator_id: int | None = None,
) -> Position:
    position = await position_repo.get_by_id(session, position_id)
    if position is None:
        raise PositionNotFoundError(position_id)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(position, field, value)
    position.updated_by_id = operator_id
    session.add(position)
    await session.flush()
    return position


async def delete_position(
    session: AsyncSession,
    position_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    position = await position_repo.get_by_id(session, position_id)
    if position is None:
        raise PositionNotFoundError(position_id)
    await position_repo.soft_delete(session, position)
    position.updated_by_id = operator_id
