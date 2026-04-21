"""通知通道管理 SSR 视图：列表 / 编辑 config(JSON) / 开关 / 测试发送。

config 在表单里用 textarea 传 JSON；保存时服务端 json.loads 校验。
测试发送：给当前通道发一条预设测试消息，便于快速验证配置正确。
"""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from starlette.responses import RedirectResponse, Response

from app.core.db import get_session
from app.models.notification_channel import NotificationChannel, NotificationType
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.templates import templates
from app.portals.flash import flash
from app.services import notifications as notify_service
from app.services.notifications.base import (
    NotificationError,
    NotificationPayload,
)

router = APIRouter(
    prefix="/notification-channels",
    dependencies=[Depends(admin_require_perm("system:notify_channel"))],
)


@router.get("", name="admin.notification_channels.list")
async def list_channels(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    stmt = select(NotificationChannel).order_by(
        col(NotificationChannel.sort_order).asc(), col(NotificationChannel.id).asc()
    )
    items = list((await session.execute(stmt)).scalars().all())
    return templates.TemplateResponse(
        request,
        "admin/notification_channels/list.html",
        {
            "current_user": current,
            "items": items,
            "NotificationType": NotificationType,
            "success": request.query_params.get("success"),
            "error": request.query_params.get("error"),
        },
    )


@router.post("/{channel_id}/toggle", name="admin.notification_channels.toggle")
async def toggle_channel(
    channel_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    channel = await session.get(NotificationChannel, channel_id)
    response = RedirectResponse("/admin/notification-channels", status_code=302)
    if channel is None:
        flash(response, "error", "通道不存在")
        return response
    channel.enabled = not channel.enabled
    channel.updated_by_id = current.id
    session.add(channel)
    await session.commit()
    await notify_service.invalidate(channel.code)
    state = "启用" if channel.enabled else "禁用"
    flash(response, "success", f"通道 {channel.code} 已{state}")
    return response


@router.get("/new", name="admin.notification_channels.new")
async def new_form(request: Request, current: AdminUser) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/notification_channels/form.html",
        {
            "current_user": current,
            "mode": "new",
            "channel": None,
            "form": {
                "config_json": "{}",
                "enabled": False,
                "sort_order": 0,
                "type": NotificationType.EMAIL_SMTP.value,
            },
            "error": None,
            "NotificationType": NotificationType,
        },
    )


@router.post("/new", name="admin.notification_channels.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: Annotated[str, Form(min_length=1, max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    type_value: Annotated[str, Form(alias="type")],
    description: Annotated[str, Form(max_length=255)] = "",
    enabled: Annotated[str, Form()] = "",
    sort_order: Annotated[int, Form()] = 0,
    config_json: Annotated[str, Form()] = "{}",
) -> Response:
    form_data = {
        "code": code,
        "name": name,
        "description": description,
        "type": type_value,
        "enabled": enabled == "on",
        "sort_order": sort_order,
        "config_json": config_json,
    }
    try:
        ntype = NotificationType(type_value)
    except ValueError:
        return _render_form_error(request, current, form_data, "未知的通道类型")

    try:
        config = json.loads(config_json or "{}")
        if not isinstance(config, dict):
            raise ValueError("config 必须是 JSON 对象")
    except (ValueError, json.JSONDecodeError) as exc:
        return _render_form_error(request, current, form_data, f"config JSON 无效：{exc}")

    # code 唯一
    stmt = select(NotificationChannel).where(NotificationChannel.code == code)
    if (await session.execute(stmt)).scalar_one_or_none() is not None:
        return _render_form_error(request, current, form_data, f"code {code!r} 已被占用")

    channel = NotificationChannel(
        code=code,
        name=name,
        type=ntype,
        description=description or None,
        enabled=enabled == "on",
        sort_order=sort_order,
        config=config,
        created_by_id=current.id,
        updated_by_id=current.id,
    )
    session.add(channel)
    await session.commit()
    await notify_service.invalidate(code)
    return RedirectResponse("/admin/notification-channels", status_code=302)


@router.get("/{channel_id}/edit", name="admin.notification_channels.edit")
async def edit_form(
    channel_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    channel = await session.get(NotificationChannel, channel_id)
    if channel is None:
        return RedirectResponse("/admin/notification-channels", status_code=302)
    return templates.TemplateResponse(
        request,
        "admin/notification_channels/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "channel": channel,
            "form": {
                "code": channel.code,
                "name": channel.name,
                "type": channel.type.value,
                "description": channel.description or "",
                "enabled": channel.enabled,
                "sort_order": channel.sort_order,
                "config_json": json.dumps(channel.config, indent=2, ensure_ascii=False),
            },
            "error": None,
            "NotificationType": NotificationType,
        },
    )


@router.post("/{channel_id}/edit", name="admin.notification_channels.update")
async def update_submit(
    channel_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    name: Annotated[str, Form(min_length=1, max_length=64)],
    description: Annotated[str, Form(max_length=255)] = "",
    enabled: Annotated[str, Form()] = "",
    sort_order: Annotated[int, Form()] = 0,
    config_json: Annotated[str, Form()] = "{}",
) -> Response:
    channel = await session.get(NotificationChannel, channel_id)
    if channel is None:
        return RedirectResponse("/admin/notification-channels", status_code=302)

    form_data: dict[str, object] = {
        "code": channel.code,
        "name": name,
        "type": channel.type.value,
        "description": description,
        "enabled": enabled == "on",
        "sort_order": sort_order,
        "config_json": config_json,
    }
    try:
        config = json.loads(config_json or "{}")
        if not isinstance(config, dict):
            raise ValueError("config 必须是 JSON 对象")
    except (ValueError, json.JSONDecodeError) as exc:
        return _render_form_error(
            request, current, form_data, f"config JSON 无效：{exc}", channel=channel, mode="edit"
        )

    channel.name = name
    channel.description = description or None
    channel.enabled = enabled == "on"
    channel.sort_order = sort_order
    channel.config = config
    channel.updated_by_id = current.id
    session.add(channel)
    await session.commit()
    await notify_service.invalidate(channel.code)
    return RedirectResponse("/admin/notification-channels", status_code=302)


@router.post("/{channel_id}/test", name="admin.notification_channels.test")
async def test_send(
    channel_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    test_to: Annotated[str, Form(max_length=200)] = "",
) -> Response:
    channel = await session.get(NotificationChannel, channel_id)
    response = RedirectResponse("/admin/notification-channels", status_code=302)
    if channel is None:
        flash(response, "error", "通道不存在")
        return response
    payload = NotificationPayload(
        subject="测试通知",
        body_text="这是来自 admin 的测试通知。如能收到说明通道配置正确。",
        body_html="<p>这是来自 admin 的<strong>测试通知</strong>。如能收到说明通道配置正确。</p>",
        to=test_to or None,
    )
    try:
        result = await notify_service.send(session, channel.code, payload)
    except NotificationError as exc:
        flash(response, "error", f"发送失败：{exc}")
        return response
    detail = f"通道 {channel.code} 投递成功"
    if result.provider_ref:
        detail += f"（ref={result.provider_ref}）"
    flash(response, "success", detail)
    return response


@router.post("/{channel_id}/delete", name="admin.notification_channels.delete")
async def delete_submit(
    channel_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    channel = await session.get(NotificationChannel, channel_id)
    if channel is not None:
        from datetime import UTC, datetime  # noqa: PLC0415 - 局部即可

        channel.deleted_at = datetime.now(UTC)
        channel.updated_by_id = current.id
        session.add(channel)
        await session.commit()
        await notify_service.invalidate(channel.code)
    return RedirectResponse("/admin/notification-channels", status_code=302)


def _render_form_error(
    request: Request,
    current: AdminUser,
    form: dict[str, object],
    error: str,
    *,
    channel: NotificationChannel | None = None,
    mode: str = "new",
) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/notification_channels/form.html",
        {
            "current_user": current,
            "mode": mode,
            "channel": channel,
            "form": form,
            "error": error,
            "NotificationType": NotificationType,
        },
        status_code=400,
    )
