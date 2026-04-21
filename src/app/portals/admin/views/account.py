"""账号中心 SSR 视图：/admin/me 查看档案 + 改基本信息 + 改密。

设计：一个 URL (/admin/me) 承载两个表单，通过 `tab` 查询参数区分当前聚焦哪个。
表单动作是不同端点（/admin/me/profile 与 /admin/me/password），避免互相干扰。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.core.db import get_session
from app.portals.admin.deps import AdminUser
from app.portals.admin.templates import templates
from app.schemas.me import PasswordChangeRequest, ProfileUpdateRequest
from app.services import account as account_service
from app.services import system_notify
from app.services.account import SamePasswordError, WrongOldPasswordError

router = APIRouter(prefix="/me")


def _build_context(
    user: AdminUser,
    *,
    tab: str = "profile",
    error: str | None = None,
    success: str | None = None,
) -> dict[str, object]:
    """模板上下文，统一生成。"""
    return {
        "current_user": user,
        "tab": tab,
        "error": error,
        "success": success,
    }


@router.get("", name="admin.me")
async def me_page(
    request: Request,
    current: AdminUser,
    tab: str = "profile",
    error: str | None = None,
    success: str | None = None,
) -> Response:
    """账号中心页；tab=profile|password 切换表单。"""
    ctx = _build_context(current, tab=tab, error=error, success=success)
    return templates.TemplateResponse(request, "admin/me.html", ctx)


@router.post("/profile", name="admin.me.profile")
async def update_profile_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    real_name: Annotated[str, Form(max_length=64)] = "",
    nickname: Annotated[str, Form(max_length=64)] = "",
    email: Annotated[str, Form(max_length=128)] = "",
    phone: Annotated[str, Form(max_length=20)] = "",
    avatar_url: Annotated[str, Form(max_length=255)] = "",
) -> Response:
    """提交档案修改；成功 302 到 /admin/me?tab=profile&success=..."""
    try:
        payload = ProfileUpdateRequest(
            real_name=real_name or None,
            nickname=nickname or None,
            email=email or None,
            phone=phone or None,
            avatar_url=avatar_url or None,
        )
        await account_service.update_profile(session, current, payload)
    except ValueError as exc:
        return templates.TemplateResponse(
            request,
            "admin/me.html",
            _build_context(current, tab="profile", error=str(exc)),
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/me?tab=profile&success=个人信息已更新", status_code=302)


@router.post("/password", name="admin.me.password")
async def change_password_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    old_password: Annotated[str, Form(min_length=1, max_length=200)],
    new_password: Annotated[str, Form(min_length=8, max_length=200)],
    confirm_password: Annotated[str, Form(min_length=8, max_length=200)],
) -> Response:
    """提交改密。"""
    try:
        payload = PasswordChangeRequest(
            old_password=old_password,
            new_password=new_password,
            confirm_password=confirm_password,
        )
        await account_service.change_password(session, current, payload)
    except (ValueError, WrongOldPasswordError, SamePasswordError) as exc:
        return templates.TemplateResponse(
            request,
            "admin/me.html",
            _build_context(current, tab="password", error=str(exc)),
            status_code=400,
        )
    await session.commit()
    await system_notify.notify_event(
        "admin.password_changed",
        f"管理员改密：{current.username}",
        extra={"user_id": current.id},
    )
    return RedirectResponse("/admin/me?tab=password&success=密码已更新", status_code=302)
