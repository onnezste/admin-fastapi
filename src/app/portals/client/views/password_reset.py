"""C 端忘记密码 + 重置密码 SSR 视图。

流程：
1. GET /forgot-password          表单页
2. POST /forgot-password         邮箱提交 → 异步发邮件 → 统一提示（防枚举）
3. GET /reset-password?token=x   重置页，读 token 到 hidden input
4. POST /reset-password          提交新密码 → 落库 → 跳 /login
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.rate_limit import rate_limit_login
from app.core.config import get_settings
from app.core.db import get_session
from app.portals.client.templates import templates
from app.repositories import member as member_repo
from app.services import password_reset as reset_service
from app.services.email_templates import render_email
from app.services.password_reset import InvalidResetTokenError
from app.tasks import send_email

router = APIRouter()


@router.get("/forgot-password", name="client.forgot_password_page")
async def forgot_page(request: Request) -> Response:
    return templates.TemplateResponse(
        request,
        "client/forgot_password.html",
        {"current_member": None, "sent": False, "error": None},
    )


@router.post(
    "/forgot-password",
    name="client.forgot_password_submit",
    dependencies=[Depends(rate_limit_login)],
)
async def forgot_submit(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    email: Annotated[str, Form(min_length=3, max_length=128)],
) -> Response:
    """与 JSON API 相同策略：账号是否存在都返相同成功页，防枚举。"""
    member = await member_repo.get_by_login(session, email)
    if member is not None and member.password_hash:
        raw = await reset_service.issue_token_for_member(
            session,
            member,
            requested_ip=request.client.host if request.client else None,
        )
        await session.commit()
        settings = get_settings()
        link = f"{settings.site_url}/reset-password?token={raw}"
        subject, html, text = render_email(
            "password_reset_member",
            site_name=settings.app_name,
            reset_link=link,
            valid_hours=1,
        )
        await send_email.kiq(
            to=email,
            subject=subject,
            body_html=html,
            body_text=text,
        )
    return templates.TemplateResponse(
        request,
        "client/forgot_password.html",
        {"current_member": None, "sent": True, "error": None},
    )


@router.get("/reset-password", name="client.reset_password_page")
async def reset_page(request: Request, token: str = "") -> Response:
    return templates.TemplateResponse(
        request,
        "client/reset_password.html",
        {"current_member": None, "token": token, "error": None},
    )


@router.post("/reset-password", name="client.reset_password_submit")
async def reset_submit(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[str, Form(min_length=16, max_length=200)],
    new_password: Annotated[str, Form(min_length=8, max_length=200)],
    confirm_password: Annotated[str, Form(min_length=8, max_length=200)],
) -> Response:
    if new_password != confirm_password:
        return templates.TemplateResponse(
            request,
            "client/reset_password.html",
            {
                "current_member": None,
                "token": token,
                "error": "两次密码不一致",
            },
            status_code=400,
        )
    try:
        await reset_service.reset_member_password(session, token, new_password)
    except InvalidResetTokenError as exc:
        return templates.TemplateResponse(
            request,
            "client/reset_password.html",
            {"current_member": None, "token": token, "error": str(exc)},
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/login?reset=1", status_code=302)
