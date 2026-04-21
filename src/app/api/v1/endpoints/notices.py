"""公告管理 REST endpoints。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.notice import NoticeStatus
from app.repositories import notice as notice_repo
from app.schemas.notice import NoticeCreate, NoticeListResponse, NoticeOut, NoticeUpdate
from app.services import notice as notice_service
from app.services.notice import NoticeNotFoundError

router = APIRouter(
    prefix="/notices",
    tags=["notices"],
    dependencies=[Depends(require_perm("system:notice"))],
)


@router.get("", response_model=NoticeListResponse)
async def list_notices(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status_filter: Annotated[NoticeStatus | None, Query(alias="status")] = None,
) -> NoticeListResponse:
    items, total = await notice_repo.list_paginated(
        session, offset=offset, limit=limit, keyword=keyword, status=status_filter
    )
    return NoticeListResponse(
        items=[NoticeOut.model_validate(n) for n in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{notice_id}", response_model=NoticeOut)
async def get_notice(
    notice_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> NoticeOut:
    notice = await notice_repo.get_by_id(session, notice_id)
    if notice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="公告不存在")
    return NoticeOut.model_validate(notice)


@router.post("", response_model=NoticeOut, status_code=status.HTTP_201_CREATED)
async def create_notice(
    payload: NoticeCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> NoticeOut:
    notice = await notice_service.create_notice(session, payload, operator_id=current.id)
    await session.commit()
    return NoticeOut.model_validate(notice)


@router.patch("/{notice_id}", response_model=NoticeOut)
async def update_notice(
    notice_id: int,
    payload: NoticeUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> NoticeOut:
    try:
        notice = await notice_service.update_notice(
            session, notice_id, payload, operator_id=current.id
        )
    except NoticeNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return NoticeOut.model_validate(notice)


@router.delete("/{notice_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_notice(
    notice_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await notice_service.delete_notice(session, notice_id, operator_id=current.id)
    except NoticeNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
