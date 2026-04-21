"""会员等级管理 REST endpoints（后台权限 system:member_level）。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.member_level import MemberLevelStatus
from app.repositories import member_level as level_repo
from app.schemas.member_level import (
    MemberLevelCreate,
    MemberLevelListResponse,
    MemberLevelOut,
    MemberLevelUpdate,
)
from app.services import member_level as level_service
from app.services.member_level import (
    MemberLevelCodeTakenError,
    MemberLevelInUseError,
    MemberLevelNotFoundError,
)

router = APIRouter(
    prefix="/member-levels",
    tags=["member-levels"],
    dependencies=[Depends(require_perm("system:member_level"))],
)


@router.get("", response_model=MemberLevelListResponse)
async def list_levels(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status_filter: Annotated[MemberLevelStatus | None, Query(alias="status")] = None,
) -> MemberLevelListResponse:
    items, total = await level_repo.list_paginated(
        session, offset=offset, limit=limit, keyword=keyword, status=status_filter
    )
    return MemberLevelListResponse(
        items=[MemberLevelOut.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{level_id}", response_model=MemberLevelOut)
async def get_level(
    level_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberLevelOut:
    level = await level_repo.get_by_id(session, level_id)
    if level is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="会员等级不存在")
    return MemberLevelOut.model_validate(level)


@router.post("", response_model=MemberLevelOut, status_code=status.HTTP_201_CREATED)
async def create_level(
    payload: MemberLevelCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberLevelOut:
    try:
        level = await level_service.create_level(session, payload, operator_id=current.id)
    except MemberLevelCodeTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return MemberLevelOut.model_validate(level)


@router.patch("/{level_id}", response_model=MemberLevelOut)
async def update_level(
    level_id: int,
    payload: MemberLevelUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberLevelOut:
    try:
        level = await level_service.update_level(session, level_id, payload, operator_id=current.id)
    except MemberLevelNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return MemberLevelOut.model_validate(level)


@router.delete("/{level_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_level(
    level_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await level_service.delete_level(session, level_id, operator_id=current.id)
    except MemberLevelNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MemberLevelInUseError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
