"""用户管理 REST endpoints。

约定：
- 所有端点需登录；变更类端点需 `system:user` 权限；
- 列表支持 offset / limit / keyword / status 过滤；
- DELETE 走软删而非物理删除。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.models.user import UserStatus
from app.rbac import rebuild_policies_from_db
from app.repositories import user as user_repo
from app.schemas.role import RoleOut
from app.schemas.user import UserCreate, UserListResponse, UserOut, UserUpdate
from app.services import user as user_service
from app.services.user import LastSuperadminError, UsernameTakenError, UserNotFoundError

router = APIRouter(
    prefix="/users",
    tags=["users"],
    dependencies=[Depends(require_perm("system:user"))],
)


@router.get("", response_model=UserListResponse)
async def list_users(
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: Annotated[int, Query(ge=0, description="偏移量")] = 0,
    limit: Annotated[int, Query(ge=1, le=200, description="每页上限")] = 20,
    keyword: Annotated[
        str | None,
        Query(description="模糊匹配用户名/姓名/昵称/邮箱/手机号"),
    ] = None,
    status_filter: Annotated[
        UserStatus | None,
        Query(alias="status", description="按状态过滤"),
    ] = None,
) -> UserListResponse:
    """分页列表用户。"""
    items, total = await user_repo.list_paginated(
        session,
        offset=offset,
        limit=limit,
        keyword=keyword,
        status=status_filter,
    )
    return UserListResponse(
        items=[UserOut.model_validate(u) for u in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{user_id}", response_model=UserOut)
async def get_user(
    user_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserOut:
    """按 id 查单个用户；软删的不返回。"""
    user = await user_repo.get_by_id(session, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return UserOut.model_validate(user)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserOut:
    """新建用户。operator_id 记入审计字段。"""
    try:
        user = await user_service.create_user(session, payload, operator_id=current.id)
    except UsernameTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return UserOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int,
    payload: UserUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserOut:
    """更新用户档案。"""
    try:
        user = await user_service.update_user(session, user_id, payload, operator_id=current.id)
    except UserNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return UserOut.model_validate(user)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """软删用户。删最后一个超级管理员会被拒绝。"""
    try:
        await user_service.delete_user(session, user_id, operator_id=current.id)
    except UserNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LastSuperadminError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()


# ---------- 用户 → 角色 授权 ----------


class UserRoleAssignment(BaseModel):
    """批量授权入参。传入的 role_ids 就是用户最终拥有的完整集合。"""

    role_ids: list[int] = Field(default_factory=list, description="期望的角色 ID 集合")


@router.get("/{user_id}/roles", response_model=list[RoleOut])
async def get_user_roles(
    user_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[RoleOut]:
    """查询用户当前绑定的角色列表。"""
    user = await user_repo.get_by_id(session, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="用户不存在")
    roles = await user_service.list_roles_for_user(session, user_id)
    return [RoleOut.model_validate(r) for r in roles]


@router.put("/{user_id}/roles", response_model=list[RoleOut])
async def set_user_roles(
    user_id: int,
    payload: UserRoleAssignment,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[RoleOut]:
    """全量覆盖用户的角色集合，并同步 Casbin 策略快照。"""
    try:
        await user_service.assign_roles_to_user(
            session, user_id, payload.role_ids, operator_id=current.id
        )
    except UserNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()

    # 重建 Casbin 快照，让新策略立刻生效
    await rebuild_policies_from_db(session)

    roles = await user_service.list_roles_for_user(session, user_id)
    return [RoleOut.model_validate(r) for r in roles]
