"""岗位管理 REST endpoints。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.position import PositionStatus
from app.repositories import position as position_repo
from app.schemas.position import (
    PositionCreate,
    PositionListResponse,
    PositionOut,
    PositionUpdate,
)
from app.services import position as position_service
from app.services.position import PositionCodeTakenError, PositionNotFoundError

router = APIRouter(
    prefix="/positions",
    tags=["positions"],
    dependencies=[Depends(require_perm("system:position"))],
)


@router.get("", response_model=PositionListResponse)
async def list_positions(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status_filter: Annotated[PositionStatus | None, Query(alias="status")] = None,
) -> PositionListResponse:
    items, total = await position_repo.list_paginated(
        session, offset=offset, limit=limit, keyword=keyword, status=status_filter
    )
    return PositionListResponse(
        items=[PositionOut.model_validate(p) for p in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{position_id}", response_model=PositionOut)
async def get_position(
    position_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PositionOut:
    position = await position_repo.get_by_id(session, position_id)
    if position is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="岗位不存在")
    return PositionOut.model_validate(position)


@router.post("", response_model=PositionOut, status_code=status.HTTP_201_CREATED)
async def create_position(
    payload: PositionCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PositionOut:
    try:
        position = await position_service.create_position(session, payload, operator_id=current.id)
    except PositionCodeTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return PositionOut.model_validate(position)


@router.patch("/{position_id}", response_model=PositionOut)
async def update_position(
    position_id: int,
    payload: PositionUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PositionOut:
    try:
        position = await position_service.update_position(
            session, position_id, payload, operator_id=current.id
        )
    except PositionNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return PositionOut.model_validate(position)


@router.delete("/{position_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_position(
    position_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await position_service.delete_position(session, position_id, operator_id=current.id)
    except PositionNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
