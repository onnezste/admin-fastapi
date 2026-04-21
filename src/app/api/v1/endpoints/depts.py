"""部门管理 REST endpoints。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.repositories import dept as dept_repo
from app.schemas.dept import DeptCreate, DeptOut, DeptUpdate
from app.services import dept as dept_service
from app.services.dept import (
    DeptCodeTakenError,
    DeptCycleError,
    DeptHasChildrenError,
    DeptNotFoundError,
    DeptParentInvalidError,
)

router = APIRouter(
    prefix="/depts",
    tags=["depts"],
    dependencies=[Depends(require_perm("system:dept"))],
)


@router.get("", response_model=list[DeptOut])
async def list_depts(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[DeptOut]:
    """全量列表（按前序排序）。"""
    items = await dept_repo.list_all(session)
    return [DeptOut.model_validate(d) for d in items]


@router.get("/{dept_id}", response_model=DeptOut)
async def get_dept(
    dept_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DeptOut:
    dept = await dept_repo.get_by_id(session, dept_id)
    if dept is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="部门不存在")
    return DeptOut.model_validate(dept)


@router.post("", response_model=DeptOut, status_code=status.HTTP_201_CREATED)
async def create_dept(
    payload: DeptCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DeptOut:
    try:
        dept = await dept_service.create_dept(session, payload, operator_id=current.id)
    except DeptCodeTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except DeptParentInvalidError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return DeptOut.model_validate(dept)


@router.patch("/{dept_id}", response_model=DeptOut)
async def update_dept(
    dept_id: int,
    payload: DeptUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DeptOut:
    try:
        dept = await dept_service.update_dept(session, dept_id, payload, operator_id=current.id)
    except DeptNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (DeptParentInvalidError, DeptCycleError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return DeptOut.model_validate(dept)


@router.delete("/{dept_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dept(
    dept_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await dept_service.delete_dept(session, dept_id, operator_id=current.id)
    except DeptNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DeptHasChildrenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
