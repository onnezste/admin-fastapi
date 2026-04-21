"""菜单管理 REST endpoints。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, require_perm
from app.core.db import get_session
from app.repositories import menu as menu_repo
from app.schemas.menu import MenuCreate, MenuOut, MenuTreeNode, MenuUpdate
from app.services import menu as menu_service
from app.services.menu import (
    MenuCodeTakenError,
    MenuCycleError,
    MenuHasChildrenError,
    MenuInUseError,
    MenuNotFoundError,
    MenuParentInvalidError,
    build_tree,
)

router = APIRouter(
    prefix="/menus",
    tags=["menus"],
    dependencies=[Depends(require_perm("system:menu"))],
)


@router.get("", response_model=list[MenuOut])
async def list_menus(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[MenuOut]:
    """扁平列表，全量（不含软删）。"""
    menus = await menu_repo.list_all(session)
    return [MenuOut.model_validate(m) for m in menus]


@router.get("/tree", response_model=list[MenuTreeNode])
async def menu_tree(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[MenuTreeNode]:
    """树形结构；供前端导航生成。"""
    return build_tree(await menu_repo.list_all(session))


@router.get("/{menu_id}", response_model=MenuOut)
async def get_menu(
    menu_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MenuOut:
    menu = await menu_repo.get_by_id(session, menu_id)
    if menu is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="菜单不存在")
    return MenuOut.model_validate(menu)


@router.post("", response_model=MenuOut, status_code=status.HTTP_201_CREATED)
async def create_menu(
    payload: MenuCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MenuOut:
    try:
        menu = await menu_service.create_menu(session, payload, operator_id=current.id)
    except MenuCodeTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except MenuParentInvalidError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return MenuOut.model_validate(menu)


@router.patch("/{menu_id}", response_model=MenuOut)
async def update_menu(
    menu_id: int,
    payload: MenuUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MenuOut:
    try:
        menu = await menu_service.update_menu(session, menu_id, payload, operator_id=current.id)
    except MenuNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (MenuParentInvalidError, MenuCycleError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return MenuOut.model_validate(menu)


@router.delete("/{menu_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_menu(
    menu_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await menu_service.delete_menu(session, menu_id, operator_id=current.id)
    except MenuNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (MenuHasChildrenError, MenuInUseError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
