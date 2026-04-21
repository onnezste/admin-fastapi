"""角色管理 REST endpoints。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.role import RoleStatus
from app.rbac import rebuild_policies_from_db
from app.repositories import role as role_repo
from app.schemas.menu import MenuOut
from app.schemas.role import RoleCreate, RoleListResponse, RoleOut, RoleUpdate
from app.services import role as role_service
from app.services.role import (
    ProtectedRoleError,
    RoleCodeTakenError,
    RoleInUseError,
    RoleNotFoundError,
)

router = APIRouter(
    prefix="/roles",
    tags=["roles"],
    dependencies=[Depends(require_perm("system:role"))],
)


@router.get("", response_model=RoleListResponse)
async def list_roles(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    keyword: Annotated[str | None, Query()] = None,
    status_filter: Annotated[RoleStatus | None, Query(alias="status")] = None,
) -> RoleListResponse:
    """分页列表。"""
    items, total = await role_repo.list_paginated(
        session,
        offset=offset,
        limit=limit,
        keyword=keyword,
        status=status_filter,
    )
    return RoleListResponse(
        items=[RoleOut.model_validate(r) for r in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{role_id}", response_model=RoleOut)
async def get_role(
    role_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RoleOut:
    """按 id 查单个角色。"""
    role = await role_repo.get_by_id(session, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="角色不存在")
    return RoleOut.model_validate(role)


@router.post("", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
async def create_role(
    payload: RoleCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RoleOut:
    """新建角色。"""
    try:
        role = await role_service.create_role(session, payload, operator_id=current.id)
    except RoleCodeTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return RoleOut.model_validate(role)


@router.patch("/{role_id}", response_model=RoleOut)
async def update_role(
    role_id: int,
    payload: RoleUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RoleOut:
    """更新角色字段。"""
    try:
        role = await role_service.update_role(session, role_id, payload, operator_id=current.id)
    except RoleNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return RoleOut.model_validate(role)


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """软删角色。"""
    try:
        await role_service.delete_role(session, role_id, operator_id=current.id)
    except RoleNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ProtectedRoleError, RoleInUseError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()


# ---------- 角色 → 菜单 授权 ----------


class RoleMenuAssignment(BaseModel):
    """批量授权入参。"""

    menu_ids: list[int] = Field(default_factory=list, description="期望绑定的菜单 ID 集合")


@router.get("/{role_id}/menus", response_model=list[MenuOut])
async def get_role_menus(
    role_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[MenuOut]:
    """查询角色当前绑定的菜单列表。"""
    role = await role_repo.get_by_id(session, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="角色不存在")
    menus = await role_service.list_menus_for_role(session, role_id)
    return [MenuOut.model_validate(m) for m in menus]


@router.put("/{role_id}/menus", response_model=list[MenuOut])
async def set_role_menus(
    role_id: int,
    payload: RoleMenuAssignment,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[MenuOut]:
    """全量覆盖角色的菜单集合，并同步 Casbin 策略快照。"""
    try:
        await role_service.assign_menus_to_role(
            session, role_id, payload.menu_ids, operator_id=current.id
        )
    except RoleNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()

    await rebuild_policies_from_db(session)

    menus = await role_service.list_menus_for_role(session, role_id)
    return [MenuOut.model_validate(m) for m in menus]
