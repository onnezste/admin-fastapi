"""职级管理 REST endpoints。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.level import LevelStatus
from app.repositories import level as level_repo
from app.schemas.level import LevelCreate, LevelListResponse, LevelOut, LevelUpdate
from app.services import level as level_service
from app.services.level import LevelCodeTakenError, LevelNotFoundError

router = APIRouter(
    prefix="/levels",
    tags=["levels"],
    dependencies=[Depends(require_perm("system:level"))],
)


@router.get("", response_model=LevelListResponse)
async def list_levels(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status_filter: Annotated[LevelStatus | None, Query(alias="status")] = None,
) -> LevelListResponse:
    items, total = await level_repo.list_paginated(
        session, offset=offset, limit=limit, keyword=keyword, status=status_filter
    )
    return LevelListResponse(
        items=[LevelOut.model_validate(l) for l in items],  # noqa: E741
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{level_id}", response_model=LevelOut)
async def get_level(
    level_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> LevelOut:
    level = await level_repo.get_by_id(session, level_id)
    if level is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="职级不存在")
    return LevelOut.model_validate(level)


@router.post("", response_model=LevelOut, status_code=status.HTTP_201_CREATED)
async def create_level(
    payload: LevelCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> LevelOut:
    try:
        level = await level_service.create_level(session, payload, operator_id=current.id)
    except LevelCodeTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return LevelOut.model_validate(level)


@router.patch("/{level_id}", response_model=LevelOut)
async def update_level(
    level_id: int,
    payload: LevelUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> LevelOut:
    try:
        level = await level_service.update_level(session, level_id, payload, operator_id=current.id)
    except LevelNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return LevelOut.model_validate(level)


@router.delete("/{level_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_level(
    level_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await level_service.delete_level(session, level_id, operator_id=current.id)
    except LevelNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
