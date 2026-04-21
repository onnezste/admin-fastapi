"""数据字典 REST endpoints：类型 + 条目嵌套。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.dict_type import DictTypeStatus
from app.repositories import dict_item as item_repo
from app.repositories import dict_type as type_repo
from app.schemas.dict import (
    DictItemCreate,
    DictItemOut,
    DictItemUpdate,
    DictTypeCreate,
    DictTypeListResponse,
    DictTypeOut,
    DictTypeUpdate,
)
from app.services import dict_item as item_service
from app.services import dict_type as type_service
from app.services.dict_item import (
    DictItemKeyTakenError,
    DictItemNotFoundError,
    DictTypeInvalidError,
)
from app.services.dict_type import (
    DictTypeCodeTakenError,
    DictTypeHasItemsError,
    DictTypeNotFoundError,
)

router = APIRouter(
    prefix="/dicts",
    tags=["dicts"],
    dependencies=[Depends(require_perm("system:dict"))],
)


# ---------- DictType ----------


@router.get("/types", response_model=DictTypeListResponse)
async def list_types(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status_filter: Annotated[DictTypeStatus | None, Query(alias="status")] = None,
) -> DictTypeListResponse:
    items, total = await type_repo.list_paginated(
        session, offset=offset, limit=limit, keyword=keyword, status=status_filter
    )
    return DictTypeListResponse(
        items=[DictTypeOut.model_validate(t) for t in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.post("/types", response_model=DictTypeOut, status_code=status.HTTP_201_CREATED)
async def create_type(
    payload: DictTypeCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DictTypeOut:
    try:
        dict_type = await type_service.create_type(session, payload, operator_id=current.id)
    except DictTypeCodeTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return DictTypeOut.model_validate(dict_type)


@router.patch("/types/{type_id}", response_model=DictTypeOut)
async def update_type(
    type_id: int,
    payload: DictTypeUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DictTypeOut:
    try:
        dict_type = await type_service.update_type(
            session, type_id, payload, operator_id=current.id
        )
    except DictTypeNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return DictTypeOut.model_validate(dict_type)


@router.delete("/types/{type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_type(
    type_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await type_service.delete_type(session, type_id, operator_id=current.id)
    except DictTypeNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DictTypeHasItemsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()


# ---------- DictItem ----------


@router.get("/types/{type_id}/items", response_model=list[DictItemOut])
async def list_items(
    type_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[DictItemOut]:
    """列出指定类型下全部条目。"""
    items = await item_repo.list_by_type(session, type_id)
    return [DictItemOut.model_validate(i) for i in items]


@router.post("/items", response_model=DictItemOut, status_code=status.HTTP_201_CREATED)
async def create_item(
    payload: DictItemCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DictItemOut:
    try:
        item = await item_service.create_item(session, payload, operator_id=current.id)
    except DictTypeInvalidError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except DictItemKeyTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return DictItemOut.model_validate(item)


@router.patch("/items/{item_id}", response_model=DictItemOut)
async def update_item(
    item_id: int,
    payload: DictItemUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DictItemOut:
    try:
        item = await item_service.update_item(session, item_id, payload, operator_id=current.id)
    except DictItemNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return DictItemOut.model_validate(item)


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(
    item_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await item_service.delete_item(session, item_id, operator_id=current.id)
    except DictItemNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
