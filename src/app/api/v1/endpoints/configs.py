"""系统配置 REST endpoints。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.config import ConfigStatus
from app.repositories import config as config_repo
from app.schemas.config import ConfigCreate, ConfigListResponse, ConfigOut, ConfigUpdate
from app.services import config as config_service
from app.services.config import ConfigKeyTakenError, ConfigNotFoundError

router = APIRouter(
    prefix="/configs",
    tags=["configs"],
    dependencies=[Depends(require_perm("system:config"))],
)


@router.get("", response_model=ConfigListResponse)
async def list_configs(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    group_name: Annotated[str | None, Query()] = None,
    status_filter: Annotated[ConfigStatus | None, Query(alias="status")] = None,
) -> ConfigListResponse:
    items, total = await config_repo.list_paginated(
        session,
        offset=offset,
        limit=limit,
        keyword=keyword,
        group_name=group_name,
        status=status_filter,
    )
    return ConfigListResponse(
        items=[ConfigOut.model_validate(c) for c in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{config_id}", response_model=ConfigOut)
async def get_config(
    config_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ConfigOut:
    config = await config_repo.get_by_id(session, config_id)
    if config is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="配置不存在")
    return ConfigOut.model_validate(config)


@router.post("", response_model=ConfigOut, status_code=status.HTTP_201_CREATED)
async def create_config(
    payload: ConfigCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ConfigOut:
    try:
        config = await config_service.create_config(session, payload, operator_id=current.id)
    except ConfigKeyTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return ConfigOut.model_validate(config)


@router.patch("/{config_id}", response_model=ConfigOut)
async def update_config(
    config_id: int,
    payload: ConfigUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ConfigOut:
    try:
        config = await config_service.update_config(
            session, config_id, payload, operator_id=current.id
        )
    except ConfigNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return ConfigOut.model_validate(config)


@router.delete("/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_config(
    config_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await config_service.delete_config(session, config_id, operator_id=current.id)
    except ConfigNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
