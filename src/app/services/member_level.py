"""MemberLevel 业务编排层。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.member_level import MemberLevel
from app.repositories import member_level as level_repo
from app.schemas.member_level import MemberLevelCreate, MemberLevelUpdate


class MemberLevelServiceError(Exception):
    """MemberLevel 服务层异常基类。"""


class MemberLevelCodeTakenError(MemberLevelServiceError):
    def __init__(self, code: str) -> None:
        super().__init__(f"会员等级标识 {code!r} 已被占用")


class MemberLevelNotFoundError(MemberLevelServiceError):
    def __init__(self, level_id: int) -> None:
        super().__init__(f"会员等级 {level_id} 不存在")


class MemberLevelInUseError(MemberLevelServiceError):
    def __init__(self, level_id: int) -> None:
        super().__init__(f"会员等级 {level_id} 仍被会员引用，不可删除")


async def create_level(
    session: AsyncSession,
    payload: MemberLevelCreate,
    *,
    operator_id: int | None = None,
) -> MemberLevel:
    if await level_repo.code_exists(session, payload.code):
        raise MemberLevelCodeTakenError(payload.code)
    level = MemberLevel(
        code=payload.code,
        name=payload.name,
        description=payload.description,
        min_points=payload.min_points,
        discount_rate=payload.discount_rate,
        benefits=payload.benefits,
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
    payload: MemberLevelUpdate,
    *,
    operator_id: int | None = None,
) -> MemberLevel:
    level = await level_repo.get_by_id(session, level_id)
    if level is None:
        raise MemberLevelNotFoundError(level_id)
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
        raise MemberLevelNotFoundError(level_id)
    if await level_repo.in_use(session, level_id):
        raise MemberLevelInUseError(level_id)
    await level_repo.soft_delete(session, level)
    level.updated_by_id = operator_id
