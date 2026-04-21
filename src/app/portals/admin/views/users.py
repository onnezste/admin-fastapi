"""用户管理 SSR 视图：列表 / 新建 / 编辑 / 删除。

约定：
- 所有页面都要 `system:user` 权限；
- 表单提交走标准 POST + 302 重定向（Post/Redirect/Get 模式），避免刷新重复提交；
- 错误态回渲原页面并附 error 字段；页面模板按需展示。
"""

from datetime import UTC, datetime, time
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalInt, OptionalStr
from app.core.db import get_session
from app.models.dept import Dept
from app.models.level import Level
from app.models.position import Position
from app.models.user import User, UserStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.portals.flash import flash
from app.rbac import rebuild_policies_from_db
from app.repositories import dept as dept_repo
from app.repositories import level as level_repo
from app.repositories import position as position_repo
from app.repositories import role as role_repo
from app.repositories import user as user_repo
from app.schemas.user import UserCreate, UserUpdate
from app.services import system_notify
from app.services import user as user_service
from app.services.export import export_rows
from app.services.user import (
    LastSuperadminError,
    UsernameTakenError,
    UserNotFoundError,
)

router = APIRouter(
    prefix="/users",
    dependencies=[Depends(admin_require_perm("system:user"))],
)

# 查询表单下拉框空值 → None 的类型别名
OptionalUserStatus = Annotated[UserStatus | None, BlankToNone]

_PAGE_SIZE = 20


async def _org_name_maps(
    session: AsyncSession,
    users: list[User],
) -> dict[str, dict[int, str]]:
    """为列表里的用户批量查对应的部门/岗位/职级名字，避免 N+1。

    返回三个 id→name 字典，模板里直接 `dept_names[u.dept_id]` 查名。
    """
    dept_ids = {u.dept_id for u in users if u.dept_id is not None}
    position_ids = {u.position_id for u in users if u.position_id is not None}
    level_ids = {u.level_id for u in users if u.level_id is not None}

    dept_map: dict[int, str] = {}
    if dept_ids:
        stmt = select(Dept.id, Dept.name).where(col(Dept.id).in_(dept_ids))
        for row in (await session.execute(stmt)).all():
            dept_map[row.id] = row.name

    position_map: dict[int, str] = {}
    if position_ids:
        stmt = select(Position.id, Position.name).where(col(Position.id).in_(position_ids))
        for row in (await session.execute(stmt)).all():
            position_map[row.id] = row.name

    level_map: dict[int, str] = {}
    if level_ids:
        stmt = select(Level.id, Level.name).where(col(Level.id).in_(level_ids))
        for row in (await session.execute(stmt)).all():
            level_map[row.id] = row.name

    return {
        "dept_names": dept_map,
        "position_names": position_map,
        "level_names": level_map,
    }


def _is_htmx(request: Request) -> bool:
    """检测 HX-Request 头：HTMX 发起的请求只需要 partial，不要整页。"""
    return request.headers.get("HX-Request") == "true"


def _parse_date(raw: str | None, *, end_of_day: bool = False) -> datetime | None:
    """HTML date 输入的 'YYYY-MM-DD' → UTC datetime；空 / 非法 → None。"""
    if not raw:
        return None
    try:
        d = datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None
    return datetime.combine(d, time.max if end_of_day else time.min, tzinfo=UTC)


@router.get("", name="admin.users.list")
async def list_users(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalUserStatus = None,
    dept_id_filter: OptionalInt = None,
    created_from: OptionalStr = None,
    created_to: OptionalStr = None,
) -> Response:
    """列表页：分页 + 关键字搜索 + 状态筛选 + 部门筛选 + 组织信息展开。

    HTMX 请求只回表格片段；普通请求回整页。
    """
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await user_repo.list_paginated(
        session,
        offset=offset,
        limit=_PAGE_SIZE,
        keyword=keyword,
        status=status_filter,
        dept_id=dept_id_filter,
        created_from=_parse_date(created_from),
        created_to=_parse_date(created_to, end_of_day=True),
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)

    org_maps = await _org_name_maps(session, items)
    all_depts = await dept_repo.list_for_select(session)

    context = {
        "current_user": current,
        "items": items,
        "total": total,
        "page": page,
        "total_pages": total_pages,
        "keyword": keyword or "",
        "status_filter": status_filter,
        "dept_id_filter": dept_id_filter,
        "created_from": created_from or "",
        "created_to": created_to or "",
        "dept_options": all_depts,
        "UserStatus": UserStatus,
        **org_maps,
    }
    template = "admin/users/_table.html" if _is_htmx(request) else "admin/users/list.html"
    return templates.TemplateResponse(request, template, context)


async def _org_options(session: AsyncSession) -> dict[str, object]:
    """拉出部门/岗位/职级三个下拉的候选项。"""
    return {
        "dept_options": await dept_repo.list_for_select(session),
        "position_options": (await position_repo.list_paginated(session, limit=200))[0],
        "level_options": (await level_repo.list_paginated(session, limit=200))[0],
    }


@router.get("/new", name="admin.users.new")
async def new_user_form(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """新建用户表单页。"""
    options = await _org_options(session)
    return templates.TemplateResponse(
        request,
        "admin/users/form.html",
        {
            "current_user": current,
            "mode": "new",
            "user": None,
            "form": {},
            "error": None,
            "UserStatus": UserStatus,
            **options,
        },
    )


def _optional_int(raw: str) -> int | None:
    """空串或 '0' 视为 None；其他按 int 解析。"""
    if raw in {"", "0"}:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


@router.post("/new", name="admin.users.create")
async def create_user_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    username: Annotated[str, Form(min_length=3, max_length=32)],
    password: Annotated[str, Form(min_length=8, max_length=200)],
    real_name: Annotated[str, Form(max_length=64)] = "",
    nickname: Annotated[str, Form(max_length=64)] = "",
    email: Annotated[str, Form(max_length=128)] = "",
    phone: Annotated[str, Form(max_length=20)] = "",
    avatar_url: Annotated[str, Form(max_length=255)] = "",
    status_value: Annotated[int, Form(alias="status")] = int(UserStatus.ACTIVE),
    dept_id: Annotated[str, Form()] = "",
    position_id: Annotated[str, Form()] = "",
    level_id: Annotated[str, Form()] = "",
) -> Response:
    """处理新建提交；成功 302 回列表，失败回渲表单并显示 error。"""
    dept_pk = _optional_int(dept_id)
    position_pk = _optional_int(position_id)
    level_pk = _optional_int(level_id)
    form_data = {
        "username": username,
        "real_name": real_name,
        "nickname": nickname,
        "email": email,
        "phone": phone,
        "avatar_url": avatar_url,
        "status": status_value,
        "dept_id": dept_pk,
        "position_id": position_pk,
        "level_id": level_pk,
    }
    try:
        payload = UserCreate(
            username=username,
            password=password,
            real_name=real_name or None,
            nickname=nickname or None,
            email=email or None,
            phone=phone or None,
            avatar_url=avatar_url or None,
            status=UserStatus(status_value),
            dept_id=dept_pk,
            position_id=position_pk,
            level_id=level_pk,
        )
        await user_service.create_user(session, payload, operator_id=current.id)
    except (UsernameTakenError, ValueError) as exc:
        options = await _org_options(session)
        return templates.TemplateResponse(
            request,
            "admin/users/form.html",
            {
                "current_user": current,
                "mode": "new",
                "user": None,
                "form": form_data,
                "error": str(exc),
                "UserStatus": UserStatus,
                **options,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/users", status_code=302)


@router.get("/{user_id}/edit", name="admin.users.edit")
async def edit_user_form(
    user_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """编辑用户表单页。"""
    user = await user_repo.get_by_id(session, user_id)
    if user is None:
        return RedirectResponse("/admin/users", status_code=302)
    options = await _org_options(session)
    return templates.TemplateResponse(
        request,
        "admin/users/form.html",
        {
            "current_user": current,
            "mode": "edit",
            "user": user,
            "form": {
                "username": user.username,
                "real_name": user.real_name or "",
                "nickname": user.nickname or "",
                "email": user.email or "",
                "phone": user.phone or "",
                "status": int(user.status),
                "dept_id": user.dept_id,
                "position_id": user.position_id,
                "level_id": user.level_id,
            },
            "error": None,
            "UserStatus": UserStatus,
            **options,
        },
    )


@router.post("/{user_id}/edit", name="admin.users.update")
async def update_user_submit(
    user_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    real_name: Annotated[str, Form(max_length=64)] = "",
    nickname: Annotated[str, Form(max_length=64)] = "",
    email: Annotated[str, Form(max_length=128)] = "",
    phone: Annotated[str, Form(max_length=20)] = "",
    avatar_url: Annotated[str, Form(max_length=255)] = "",
    status_value: Annotated[int, Form(alias="status")] = int(UserStatus.ACTIVE),
    dept_id: Annotated[str, Form()] = "",
    position_id: Annotated[str, Form()] = "",
    level_id: Annotated[str, Form()] = "",
) -> Response:
    """处理编辑提交。"""
    dept_pk = _optional_int(dept_id)
    position_pk = _optional_int(position_id)
    level_pk = _optional_int(level_id)
    try:
        payload = UserUpdate(
            real_name=real_name or None,
            nickname=nickname or None,
            email=email or None,
            phone=phone or None,
            avatar_url=avatar_url or None,
            status=UserStatus(status_value),
            dept_id=dept_pk,
            position_id=position_pk,
            level_id=level_pk,
        )
        await user_service.update_user(session, user_id, payload, operator_id=current.id)
    except (UserNotFoundError, ValueError) as exc:
        user = await user_repo.get_by_id(session, user_id)
        options = await _org_options(session)
        return templates.TemplateResponse(
            request,
            "admin/users/form.html",
            {
                "current_user": current,
                "mode": "edit",
                "user": user,
                "form": {
                    "username": user.username if user else "",
                    "real_name": real_name,
                    "nickname": nickname,
                    "email": email,
                    "phone": phone,
                    "avatar_url": avatar_url,
                    "status": status_value,
                    "dept_id": dept_pk,
                    "position_id": position_pk,
                    "level_id": level_pk,
                },
                "error": str(exc),
                "UserStatus": UserStatus,
                **options,
            },
            status_code=400,
        )
    await session.commit()
    return RedirectResponse("/admin/users", status_code=302)


@router.post("/{user_id}/delete", name="admin.users.delete")
async def delete_user_submit(
    user_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """删除（软删）用户。

    - HTMX 请求：成功后重新渲染表格 partial 返回；失败时附 error 一并渲染；
    - 普通表单提交：走 302 Post/Redirect/Get。
    """
    error_msg: str | None = None
    try:
        await user_service.delete_user(session, user_id, operator_id=current.id)
        await session.commit()
    except UserNotFoundError:
        pass  # 目标已不存在当成功处理：列表里自然不会再出现
    except LastSuperadminError as exc:
        error_msg = str(exc)

    if _is_htmx(request):
        # 复用 list_users 的查询路径，返回 partial
        items, total = await user_repo.list_paginated(session, offset=0, limit=_PAGE_SIZE)
        total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
        org_maps = await _org_name_maps(session, items)
        all_depts = await dept_repo.list_for_select(session)
        # error_msg 通过 query_params 传给 partial（partial 里读 request.query_params）
        if error_msg is not None:
            request.scope["query_string"] = f"error={error_msg}".encode()
        return templates.TemplateResponse(
            request,
            "admin/users/_table.html",
            {
                "current_user": current,
                "items": items,
                "total": total,
                "page": 1,
                "total_pages": total_pages,
                "keyword": "",
                "status_filter": None,
                "dept_id_filter": None,
                "dept_options": all_depts,
                "UserStatus": UserStatus,
                **org_maps,
            },
        )

    return admin_redirect("/admin/users", error=error_msg)


# ---------- 导出 ----------


@router.get("/export", name="admin.users.export")
async def export_users(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    fmt: Annotated[str, "格式 csv / xlsx"] = "csv",
    keyword: OptionalStr = None,
    status_filter: OptionalUserStatus = None,
    dept_id_filter: OptionalInt = None,
) -> Response:
    """按当前筛选条件导出全部匹配用户。"""
    if fmt not in {"csv", "xlsx"}:
        return admin_redirect("/admin/users", error="导出格式仅支持 csv / xlsx")

    # 一次性拉全量（筛选后的），不走分页。500 万规模要改成流式 chunk。
    items, _ = await user_repo.list_paginated(
        session,
        offset=0,
        limit=100_000,
        keyword=keyword,
        status=status_filter,
        dept_id=dept_id_filter,
    )
    org = await _org_name_maps(session, items)

    header: list[object] = [
        "ID",
        "用户名",
        "真实姓名",
        "昵称",
        "邮箱",
        "手机",
        "状态",
        "部门",
        "岗位",
        "职级",
        "最近登录",
        "创建时间",
    ]
    rows: list[list[object]] = [header]
    status_label = {
        UserStatus.ACTIVE: "启用",
        UserStatus.DISABLED: "禁用",
        UserStatus.LOCKED: "锁定",
    }
    for u in items:
        rows.append(
            [
                u.id,
                u.username,
                u.real_name or "",
                u.nickname or "",
                u.email or "",
                u.phone or "",
                status_label.get(u.status, str(u.status)),
                org["dept_names"].get(u.dept_id or 0, "") if u.dept_id else "",
                org["position_names"].get(u.position_id or 0, "") if u.position_id else "",
                org["level_names"].get(u.level_id or 0, "") if u.level_id else "",
                u.last_login_at.strftime("%Y-%m-%d %H:%M") if u.last_login_at else "",
                u.created_at.strftime("%Y-%m-%d %H:%M") if u.created_at else "",
            ]
        )

    body, mime, filename = export_rows(rows, fmt=fmt, basename="users")  # type: ignore[arg-type]
    return Response(
        content=body,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------- 批量操作 ----------


@router.post("/bulk", name="admin.users.bulk")
async def users_bulk_action(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """列表页批量操作：启用 / 禁用 / 锁定 / 删除。

    Form 字段：
    - action: "activate" / "disable" / "lock" / "delete"
    - ids: 多个 id（ids=1&ids=2&ids=3）
    """
    form = await request.form()
    action = str(form.get("action") or "")
    raw_ids = [x for x in form.getlist("ids") if isinstance(x, str)]
    try:
        ids = [int(x) for x in raw_ids]
    except ValueError:
        return admin_redirect("/admin/users", error="提交的 ID 列表非法")

    if not ids:
        return admin_redirect("/admin/users", error="请至少选择一条")

    error_msg: str | None = None
    changed = 0
    try:
        if action == "activate":
            changed = await user_service.bulk_set_status(
                session,
                ids,
                UserStatus.ACTIVE,
                operator_id=current.id,
            )
        elif action == "disable":
            changed = await user_service.bulk_set_status(
                session,
                ids,
                UserStatus.DISABLED,
                operator_id=current.id,
            )
        elif action == "lock":
            changed = await user_service.bulk_set_status(
                session,
                ids,
                UserStatus.LOCKED,
                operator_id=current.id,
            )
        elif action == "delete":
            changed = await user_service.bulk_delete(session, ids, operator_id=current.id)
        else:
            error_msg = f"未知操作：{action}"
    except LastSuperadminError as exc:
        error_msg = str(exc)

    if error_msg:
        return admin_redirect("/admin/users", error=error_msg)
    await session.commit()
    response = RedirectResponse("/admin/users", status_code=302)
    flash(response, "success", f"批量 {action} 已处理 {changed} 条")
    return response


# ---------- 用户 → 角色 授权 ----------


@router.get("/{user_id}/roles", name="admin.users.roles")
async def user_roles_form(
    user_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """授权表单：显示当前用户 + 所有可选角色 + 已选中项。"""
    user = await user_repo.get_by_id(session, user_id)
    if user is None:
        return RedirectResponse("/admin/users", status_code=302)

    all_roles = await role_repo.list_all_active(session)
    assigned = await user_service.list_roles_for_user(session, user_id)
    assigned_ids = {r.id for r in assigned}

    return templates.TemplateResponse(
        request,
        "admin/users/roles.html",
        {
            "current_user": current,
            "user": user,
            "all_roles": all_roles,
            "assigned_ids": assigned_ids,
            "error": None,
        },
    )


@router.post("/{user_id}/roles", name="admin.users.roles_submit")
async def user_roles_submit(
    user_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """接收 form 的多选 role_ids；成功后同步 Casbin。"""
    # FastAPI 无法直接用 Annotated[list[int], Form()] 接 HTML 多选框，手动解析
    form = await request.form()
    raw_ids = form.getlist("role_ids")
    try:
        role_ids = [int(x) for x in raw_ids if isinstance(x, str)]
    except ValueError:
        role_ids = []

    try:
        await user_service.assign_roles_to_user(session, user_id, role_ids, operator_id=current.id)
    except UserNotFoundError:
        return RedirectResponse("/admin/users", status_code=302)
    except ValueError as exc:
        return admin_redirect(f"/admin/users/{user_id}/roles", error=str(exc))
    await session.commit()

    await rebuild_policies_from_db(session)

    await system_notify.notify_event(
        "admin.role_assigned",
        f"管理员 {current.username} 为用户 {user_id} 分配角色",
        extra={"operator_id": current.id, "target_user_id": user_id, "role_ids": role_ids},
    )
    return RedirectResponse("/admin/users", status_code=302)
