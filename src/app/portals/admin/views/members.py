"""会员管理 SSR 视图（后台）。"""

import contextlib
import json
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalInt, OptionalStr
from app.core.db import get_session
from app.models.member import MemberGender, MemberSource, MemberStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.portals.flash import flash
from app.repositories import member as member_repo
from app.repositories import member_level as level_repo
from app.schemas.member import MemberCreate, MemberUpdate
from app.services import import_members as importer
from app.services import member as member_service
from app.services.export import export_rows
from app.services.member import (
    MemberEmailTakenError,
    MemberMobileTakenError,
    MemberNotFoundError,
    MemberUsernameTakenError,
)

router = APIRouter(
    prefix="/members",
    dependencies=[Depends(admin_require_perm("system:member"))],
)

OptionalMemberStatus = Annotated[MemberStatus | None, BlankToNone]

_PAGE_SIZE = 20


def _parse_birthday(raw: str) -> date | None:
    """HTML date 输入返回 'YYYY-MM-DD'；空串 / 非法 → None。"""
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _empty_to_none(raw: str) -> str | None:
    return raw or None


@router.get("", name="admin.members.list")
async def list_members(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalMemberStatus = None,
    level_id_filter: OptionalInt = None,
) -> Response:
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await member_repo.list_paginated(
        session,
        offset=offset,
        limit=_PAGE_SIZE,
        keyword=keyword,
        status=status_filter,
        level_id=level_id_filter,
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    levels = await level_repo.list_for_select(session)
    level_names = {lvl.id: lvl.name for lvl in levels if lvl.id is not None}
    return templates.TemplateResponse(
        request,
        "admin/members/list.html",
        {
            "current_user": current,
            "items": items,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "keyword": keyword or "",
            "status_filter": status_filter,
            "level_id_filter": level_id_filter,
            "level_options": levels,
            "level_names": level_names,
            "MemberStatus": MemberStatus,
            "MemberGender": MemberGender,
        },
    )


@router.get("/new", name="admin.members.new")
async def new_form(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    levels = await level_repo.list_for_select(session)
    return templates.TemplateResponse(
        request,
        "admin/members/form.html",
        {
            "current_user": current,
            "mode": "new",
            "member": None,
            "form": {
                "status": int(MemberStatus.ACTIVE),
                "gender": int(MemberGender.UNKNOWN),
                "source": int(MemberSource.IMPORT),
                "points": 0,
            },
            "error": None,
            "level_options": levels,
            "MemberStatus": MemberStatus,
            "MemberGender": MemberGender,
            "MemberSource": MemberSource,
        },
    )


@router.post("/new", name="admin.members.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    username: Annotated[str, Form(max_length=32)] = "",
    mobile: Annotated[str, Form(max_length=20)] = "",
    email: Annotated[str, Form(max_length=128)] = "",
    password: Annotated[str, Form(max_length=200)] = "",
    nickname: Annotated[str, Form(max_length=64)] = "",
    avatar_url: Annotated[str, Form(max_length=255)] = "",
    gender_value: Annotated[int, Form(alias="gender")] = int(MemberGender.UNKNOWN),
    birthday: Annotated[str, Form()] = "",
    bio: Annotated[str, Form(max_length=255)] = "",
    level_id_raw: Annotated[str, Form(alias="level_id")] = "",
    points: Annotated[int, Form(ge=0)] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(MemberStatus.ACTIVE),
) -> Response:
    level_pk = int(level_id_raw) if level_id_raw.strip() else None
    birthday_date = _parse_birthday(birthday)
    form_data = {
        "username": username,
        "mobile": mobile,
        "email": email,
        "nickname": nickname,
        "avatar_url": avatar_url,
        "gender": gender_value,
        "birthday": birthday,
        "bio": bio,
        "level_id": level_pk,
        "points": points,
        "status": status_value,
        "source": int(MemberSource.IMPORT),
    }
    try:
        payload = MemberCreate(
            username=_empty_to_none(username),
            mobile=_empty_to_none(mobile),
            email=_empty_to_none(email),
            password=_empty_to_none(password),
            nickname=_empty_to_none(nickname),
            avatar_url=_empty_to_none(avatar_url),
            gender=MemberGender(gender_value),
            birthday=birthday_date,
            bio=_empty_to_none(bio),
            level_id=level_pk,
            points=points,
            status=MemberStatus(status_value),
            source=MemberSource.IMPORT,
        )
        await member_service.create_member(session, payload, operator_id=current.id)
    except (
        MemberUsernameTakenError,
        MemberMobileTakenError,
        MemberEmailTakenError,
        ValueError,
    ) as exc:
        levels = await level_repo.list_for_select(session)
        return templates.TemplateResponse(
            request,
            "admin/members/form.html",
            {
                "current_user": current,
                "mode": "new",
                "member": None,
                "form": form_data,
                "error": str(exc),
                "level_options": levels,
                "MemberStatus": MemberStatus,
                "MemberGender": MemberGender,
                "MemberSource": MemberSource,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/members", status_code=302)


@router.get("/{member_id}/edit", name="admin.members.edit")
async def edit_form(
    member_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    member = await member_repo.get_by_id(session, member_id)
    if member is None:
        return RedirectResponse("/admin/members", status_code=302)
    levels = await level_repo.list_for_select(session)
    return templates.TemplateResponse(
        request,
        "admin/members/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "member": member,
            "form": {
                "username": member.username or "",
                "mobile": member.mobile or "",
                "email": member.email or "",
                "nickname": member.nickname or "",
                "avatar_url": member.avatar_url or "",
                "gender": int(member.gender),
                "birthday": member.birthday.isoformat() if member.birthday else "",
                "bio": member.bio or "",
                "level_id": member.level_id,
                "points": member.points,
                "status": int(member.status),
                "source": int(member.source),
            },
            "error": None,
            "level_options": levels,
            "MemberStatus": MemberStatus,
            "MemberGender": MemberGender,
            "MemberSource": MemberSource,
        },
    )


@router.post("/{member_id}/edit", name="admin.members.update")
async def update_submit(
    member_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    mobile: Annotated[str, Form(max_length=20)] = "",
    email: Annotated[str, Form(max_length=128)] = "",
    nickname: Annotated[str, Form(max_length=64)] = "",
    avatar_url: Annotated[str, Form(max_length=255)] = "",
    gender_value: Annotated[int, Form(alias="gender")] = int(MemberGender.UNKNOWN),
    birthday: Annotated[str, Form()] = "",
    bio: Annotated[str, Form(max_length=255)] = "",
    level_id_raw: Annotated[str, Form(alias="level_id")] = "",
    points: Annotated[int, Form(ge=0)] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(MemberStatus.ACTIVE),
) -> Response:
    level_pk = int(level_id_raw) if level_id_raw.strip() else None
    try:
        payload = MemberUpdate(
            mobile=_empty_to_none(mobile),
            email=_empty_to_none(email),
            nickname=_empty_to_none(nickname),
            avatar_url=_empty_to_none(avatar_url),
            gender=MemberGender(gender_value),
            birthday=_parse_birthday(birthday),
            bio=_empty_to_none(bio),
            level_id=level_pk,
            points=points,
            status=MemberStatus(status_value),
        )
        await member_service.update_member(session, member_id, payload, operator_id=current.id)
    except (
        MemberNotFoundError,
        MemberMobileTakenError,
        MemberEmailTakenError,
        ValueError,
    ) as exc:
        member = await member_repo.get_by_id(session, member_id)
        levels = await level_repo.list_for_select(session)
        return templates.TemplateResponse(
            request,
            "admin/members/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "member": member,
                "form": {
                    "username": member.username if member else "",
                    "mobile": mobile,
                    "email": email,
                    "nickname": nickname,
                    "avatar_url": avatar_url,
                    "gender": gender_value,
                    "birthday": birthday,
                    "bio": bio,
                    "level_id": level_pk,
                    "points": points,
                    "status": status_value,
                    "source": int(member.source) if member else int(MemberSource.IMPORT),
                },
                "error": str(exc),
                "level_options": levels,
                "MemberStatus": MemberStatus,
                "MemberGender": MemberGender,
                "MemberSource": MemberSource,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/members", status_code=302)


@router.post("/{member_id}/reset-password", name="admin.members.reset_password")
async def reset_password_submit(
    member_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    new_password: Annotated[str, Form(min_length=8, max_length=200)],
) -> Response:
    try:
        await member_service.reset_password(
            session, member_id, new_password, operator_id=current.id
        )
    except MemberNotFoundError as exc:
        return admin_redirect("/admin/members", error=str(exc))
    await session.commit()
    return RedirectResponse(f"/admin/members/{member_id}/edit", status_code=302)


@router.post("/{member_id}/delete", name="admin.members.delete")
async def delete_submit(
    member_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    with contextlib.suppress(MemberNotFoundError):
        await member_service.delete_member(session, member_id, operator_id=current.id)
    await session.commit()
    return RedirectResponse("/admin/members", status_code=302)


@router.get("/export", name="admin.members.export")
async def export_members(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    fmt: Annotated[str, "格式 csv / xlsx"] = "csv",
    keyword: OptionalStr = None,
    status_filter: OptionalMemberStatus = None,
    level_id_filter: OptionalInt = None,
) -> Response:
    """按当前筛选条件导出会员列表（不含密码等敏感字段）。"""
    if fmt not in {"csv", "xlsx"}:
        return admin_redirect("/admin/members", error="导出格式仅支持 csv / xlsx")

    items, _ = await member_repo.list_paginated(
        session,
        offset=0,
        limit=100_000,
        keyword=keyword,
        status=status_filter,
        level_id=level_id_filter,
    )
    level_ids = {m.level_id for m in items if m.level_id}
    level_names: dict[int, str] = {}
    if level_ids:
        levels, _ = await level_repo.list_paginated(session, limit=1000)
        level_names = {lvl.id: lvl.name for lvl in levels if lvl.id in level_ids}

    status_label = {
        MemberStatus.ACTIVE: "启用",
        MemberStatus.DISABLED: "禁用",
        MemberStatus.LOCKED: "锁定",
    }
    header: list[object] = [
        "ID",
        "用户名",
        "昵称",
        "手机号",
        "邮箱",
        "等级",
        "积分",
        "状态",
        "性别",
        "注册时间",
    ]
    rows: list[list[object]] = [header]
    for m in items:
        rows.append(
            [
                m.id,
                m.username or "",
                m.nickname or "",
                m.mobile or "",
                m.email or "",
                level_names.get(m.level_id or 0, ""),
                m.points,
                status_label.get(m.status, str(m.status)),
                m.gender.name if m.gender else "",
                m.registered_at.strftime("%Y-%m-%d %H:%M") if m.registered_at else "",
            ]
        )

    body, mime, filename = export_rows(rows, fmt=fmt, basename="members")  # type: ignore[arg-type]
    return Response(
        content=body,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/import", name="admin.members.import")
async def import_form(
    request: Request,
    current: AdminUser,
) -> Response:
    """导入页：上传 + 预览入口。"""
    return templates.TemplateResponse(
        request,
        "admin/members/import.html",
        {"current_user": current, "preview": None, "error": None},
    )


_MAX_IMPORT_BYTES = 5 * 1024 * 1024  # 单次上传上限 5MB


@router.post("/import/preview", name="admin.members.import_preview")
async def import_preview_submit(
    request: Request,
    current: AdminUser,
    file: Annotated[UploadFile, File()],
) -> Response:
    """接收上传文件，解析 + 预校验；把结果渲染到预览页。"""
    raw = await file.read()
    if len(raw) > _MAX_IMPORT_BYTES:
        return templates.TemplateResponse(
            request,
            "admin/members/import.html",
            {"current_user": current, "preview": None, "error": "文件过大（上限 5MB）"},
            status_code=413,
        )

    name = (file.filename or "").lower()
    try:
        if name.endswith(".xlsx"):
            rows = importer.parse_xlsx(raw)
        elif name.endswith(".csv"):
            rows = importer.parse_csv(raw)
        else:
            return templates.TemplateResponse(
                request,
                "admin/members/import.html",
                {"current_user": current, "preview": None, "error": "仅支持 CSV / XLSX"},
                status_code=400,
            )
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "admin/members/import.html",
            {"current_user": current, "preview": None, "error": f"解析失败: {exc}"},
            status_code=400,
        )

    preview = importer.build_preview(rows)
    # 把 ok_rows 序列化到 hidden field，供第二阶段 commit 不再解析文件
    payload = json.dumps(
        [row.model_dump(mode="json") for row in preview.ok_rows],
        ensure_ascii=False,
    )
    return templates.TemplateResponse(
        request,
        "admin/members/import.html",
        {
            "current_user": current,
            "preview": preview,
            "preview_payload": payload,
            "error": None,
        },
    )


@router.post("/import/commit", name="admin.members.import_commit")
async def import_commit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    payload: Annotated[str, Form()],
) -> Response:
    """第二阶段：读预览 hidden 字段的 JSON，直接入库。"""
    try:
        records = json.loads(payload)
    except ValueError:
        return admin_redirect("/admin/members/import", error="预览数据解析失败，请重传")
    if not isinstance(records, list):
        return admin_redirect("/admin/members/import", error="预览数据格式错误")

    preview = importer.ImportPreview(
        ok_rows=[MemberCreate.model_validate(r) for r in records],
    )
    inserted, errors = await importer.commit_preview(
        session,
        preview,
        operator_id=current.id,
    )
    await session.commit()
    response = RedirectResponse("/admin/members", status_code=302)
    msg = f"成功导入 {inserted} 条" + (f"，{len(errors)} 条冲突跳过" if errors else "")
    flash(response, "success" if inserted else "warning", msg)
    return response


@router.post("/bulk", name="admin.members.bulk")
async def members_bulk_action(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """批量：启用/禁用/锁定/删除会员。

    Form: action + ids[]
    """
    form = await request.form()
    action = str(form.get("action") or "")
    raw_ids = [x for x in form.getlist("ids") if isinstance(x, str)]
    try:
        ids = [int(x) for x in raw_ids]
    except ValueError:
        return admin_redirect("/admin/members", error="提交的 ID 列表非法")
    if not ids:
        return admin_redirect("/admin/members", error="请至少选择一条")

    changed = 0
    if action == "activate":
        changed = await member_service.bulk_set_status(
            session,
            ids,
            MemberStatus.ACTIVE,
            operator_id=current.id,
        )
    elif action == "disable":
        changed = await member_service.bulk_set_status(
            session,
            ids,
            MemberStatus.DISABLED,
            operator_id=current.id,
        )
    elif action == "lock":
        changed = await member_service.bulk_set_status(
            session,
            ids,
            MemberStatus.LOCKED,
            operator_id=current.id,
        )
    elif action == "delete":
        changed = await member_service.bulk_delete(session, ids, operator_id=current.id)
    else:
        return admin_redirect("/admin/members", error=f"未知操作：{action}")

    await session.commit()
    response = RedirectResponse("/admin/members", status_code=302)
    flash(response, "success", f"批量 {action} 已处理 {changed} 条")
    return response
