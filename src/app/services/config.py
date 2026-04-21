"""Config 业务编排层。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.config import Config
from app.repositories import config as config_repo
from app.schemas.config import ConfigCreate, ConfigUpdate


class ConfigServiceError(Exception):
    """Config 服务层异常基类。"""


class ConfigKeyTakenError(ConfigServiceError):
    def __init__(self, key: str) -> None:
        super().__init__(f"配置键 {key!r} 已被占用")


class ConfigNotFoundError(ConfigServiceError):
    def __init__(self, config_id: int) -> None:
        super().__init__(f"配置 {config_id} 不存在")


async def create_config(
    session: AsyncSession,
    payload: ConfigCreate,
    *,
    operator_id: int | None = None,
) -> Config:
    if await config_repo.key_exists(session, payload.key):
        raise ConfigKeyTakenError(payload.key)
    config = Config(
        key=payload.key,
        name=payload.name,
        value=payload.value,
        description=payload.description,
        group_name=payload.group_name,
        sort_order=payload.sort_order,
        status=payload.status,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(config)
    await session.flush()
    return config


async def update_config(
    session: AsyncSession,
    config_id: int,
    payload: ConfigUpdate,
    *,
    operator_id: int | None = None,
) -> Config:
    config = await config_repo.get_by_id(session, config_id)
    if config is None:
        raise ConfigNotFoundError(config_id)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(config, field, value)
    config.updated_by_id = operator_id
    session.add(config)
    await session.flush()
    return config


async def delete_config(
    session: AsyncSession,
    config_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    config = await config_repo.get_by_id(session, config_id)
    if config is None:
        raise ConfigNotFoundError(config_id)
    await config_repo.soft_delete(session, config)
    config.updated_by_id = operator_id
