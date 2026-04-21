"""会员管理 REST endpoints（后台权限 system:member）。

注意：这里是**后台管理员**操作会员的接口；
C 端会员自己的注册/登录/改资料走 `/api/v1/member-auth/*`。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.member import MemberStatus
from app.repositories import member as member_repo
from app.schemas.member import (
    MemberCreate,
    MemberListResponse,
    MemberOut,
    MemberPasswordReset,
    MemberUpdate,
)
from app.services import member as member_service
from app.services.member import (
    MemberEmailTakenError,
    MemberMobileTakenError,
    MemberNotFoundError,
    MemberUsernameTakenError,
)

router = APIRouter(
    prefix="/members",
    tags=["members"],
    dependencies=[Depends(require_perm("system:member"))],
)


def _conflict_from(exc: Exception) -> HTTPException:
    """统一把三种 *TakenError 转 409。"""
    return HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("", response_model=MemberListResponse)
async def list_members(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status_filter: Annotated[MemberStatus | None, Query(alias="status")] = None,
    level_id: Annotated[int | None, Query()] = None,
) -> MemberListResponse:
    items, total = await member_repo.list_paginated(
        session,
        offset=offset,
        limit=limit,
        keyword=keyword,
        status=status_filter,
        level_id=level_id,
    )
    return MemberListResponse(
        items=[MemberOut.model_validate(m) for m in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{member_id}", response_model=MemberOut)
async def get_member(
    member_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberOut:
    member = await member_repo.get_by_id(session, member_id)
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="会员不存在")
    return MemberOut.model_validate(member)


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def create_member(
    payload: MemberCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberOut:
    try:
        member = await member_service.create_member(session, payload, operator_id=current.id)
    except (MemberUsernameTakenError, MemberMobileTakenError, MemberEmailTakenError) as exc:
        raise _conflict_from(exc) from exc
    await session.commit()
    return MemberOut.model_validate(member)


@router.patch("/{member_id}", response_model=MemberOut)
async def update_member(
    member_id: int,
    payload: MemberUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MemberOut:
    try:
        member = await member_service.update_member(
            session, member_id, payload, operator_id=current.id
        )
    except MemberNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (MemberMobileTakenError, MemberEmailTakenError) as exc:
        raise _conflict_from(exc) from exc
    await session.commit()
    return MemberOut.model_validate(member)


@router.post("/{member_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    member_id: int,
    payload: MemberPasswordReset,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await member_service.reset_password(
            session, member_id, payload.new_password, operator_id=current.id
        )
    except MemberNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()


@router.delete("/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_member(
    member_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await member_service.delete_member(session, member_id, operator_id=current.id)
    except MemberNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
