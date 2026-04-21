"""Level 业务编排层。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.level import Level
from app.repositories import level as level_repo
from app.schemas.level import LevelCreate, LevelUpdate


class LevelServiceError(Exception):
    """Level 服务层异常基类。"""


class LevelCodeTakenError(LevelServiceError):
    def __init__(self, code: str) -> None:
        super().__init__(f"职级标识 {code!r} 已被占用")


class LevelNotFoundError(LevelServiceError):
    def __init__(self, level_id: int) -> None:
        super().__init__(f"职级 {level_id} 不存在")


async def create_level(
    session: AsyncSession,
    payload: LevelCreate,
    *,
    operator_id: int | None = None,
) -> Level:
    if await level_repo.code_exists(session, payload.code):
        raise LevelCodeTakenError(payload.code)
    level = Level(
        code=payload.code,
        name=payload.name,
        description=payload.description,
        sort_order=payload.sort_order,
        status=payload.status,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(level)
    await session.flush()
    return level


async def update_level(
    session: AsyncSession,
    level_id: int,
    payload: LevelUpdate,
    *,
    operator_id: int | None = None,
) -> Level:
    level = await level_repo.get_by_id(session, level_id)
    if level is None:
        raise LevelNotFoundError(level_id)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(level, field, value)
    level.updated_by_id = operator_id
    session.add(level)
    await session.flush()
    return level


async def delete_level(
    session: AsyncSession,
    level_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    level = await level_repo.get_by_id(session, level_id)
    if level is None:
        raise LevelNotFoundError(level_id)
    await level_repo.soft_delete(session, level)
    level.updated_by_id = operator_id
