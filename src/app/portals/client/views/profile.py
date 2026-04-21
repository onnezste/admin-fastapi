"""会员中心：查看 / 修改自身档案、改密。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.core.db import get_session
from app.models.member import MemberGender
from app.portals.client.deps import CurrentMember
from app.portals.client.templates import templates
from app.schemas.member_auth import (
    MemberPasswordChangeRequest,
    MemberProfileUpdateRequest,
)
from app.services import member_auth as auth_service
from app.services.member import MemberEmailTakenError
from app.services.member_auth import MemberPasswordMismatchError

router = APIRouter()


@router.get("/me", name="client.me")
async def me_page(request: Request, current: CurrentMember) -> Response:
    """会员中心页。"""
    return templates.TemplateResponse(
        request,
        "client/profile.html",
        {
            "current_member": current,
            "form_error": None,
            "pw_error": None,
            "success": None,
            "MemberGender": MemberGender,
        },
    )


@router.post("/me/profile", name="client.me.update_profile")
async def update_profile_submit(
    request: Request,
    current: CurrentMember,
    session: Annotated[AsyncSession, Depends(get_session)],
    nickname: Annotated[str, Form(max_length=64)] = "",
    bio: Annotated[str, Form(max_length=255)] = "",
    email: Annotated[str, Form(max_length=128)] = "",
    avatar_url: Annotated[str, Form(max_length=255)] = "",
    gender_value: Annotated[int, Form(alias="gender")] = 0,
) -> Response:
    try:
        payload = MemberProfileUpdateRequest(
            nickname=nickname or None,
            bio=bio or None,
            email=email or None,
            avatar_url=avatar_url or None,
            gender=MemberGender(gender_value),
        )
        await auth_service.update_profile(session, current, payload)
    except (MemberEmailTakenError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "client/profile.html",
            {
                "current_member": current,
                "form_error": str(exc),
                "pw_error": None,
                "success": None,
                "MemberGender": MemberGender,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/me?success=profile", status_code=302)


@router.post("/me/password", name="client.me.change_password")
async def change_password_submit(
    request: Request,
    current: CurrentMember,
    session: Annotated[AsyncSession, Depends(get_session)],
    old_password: Annotated[str, Form(min_length=1, max_length=200)],
    new_password: Annotated[str, Form(min_length=8, max_length=200)],
    confirm_password: Annotated[str, Form(min_length=8, max_length=200)],
) -> Response:
    try:
        payload = MemberPasswordChangeRequest(
            old_password=old_password,
            new_password=new_password,
            confirm_password=confirm_password,
        )
        await auth_service.change_password(session, current, payload)
    except (MemberPasswordMismatchError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "client/profile.html",
            {
                "current_member": current,
                "form_error": None,
                "pw_error": str(exc),
                "success": None,
                "MemberGender": MemberGender,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/me?success=password", status_code=302)
