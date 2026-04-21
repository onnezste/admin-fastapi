"""Admin 首页 / 仪表盘。

聚合若干小查询：
- 用户 / 角色 / 菜单总数（已软删不算）
- 最近 7 天每天"最近登录落在这天"的用户数（简化版 DAU）
- 按状态分组的用户数（启用/禁用/锁定）
- 最新 5 条已发布公告
"""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, select
from starlette.responses import Response

from app.core.db import get_session
from app.models.menu import Menu
from app.models.notice import Notice, NoticeStatus
from app.models.role import Role
from app.models.user import User, UserStatus
from app.portals.admin.deps import AdminUser
from app.portals.admin.templates import templates

router = APIRouter()


_LOGIN_TREND_DAYS = 7


async def _login_trend(session: AsyncSession) -> tuple[list[str], list[int]]:
    """最近 7 天的"最近登录落在该日"的用户数；补零未出现的日。

    返回 (date 字符串列表 'MM-DD', 计数列表)；长度必为 7。
    """
    now = datetime.now(UTC)
    start = (now - timedelta(days=_LOGIN_TREND_DAYS - 1)).date()

    # 按日期分组统计；只看未软删 + 最近登录在窗口内的用户
    window_start = datetime.combine(start, datetime.min.time(), tzinfo=UTC)
    stmt = (
        select(
            func.date(User.last_login_at).label("day"),
            func.count().label("cnt"),
        )
        .where(
            col(User.deleted_at).is_(None),
            col(User.last_login_at).is_not(None),
            col(User.last_login_at) >= window_start,
        )
        .group_by(func.date(User.last_login_at))
    )
    result = await session.execute(stmt)
    by_day: dict[date, int] = {row.day: row.cnt for row in result}

    labels: list[str] = []
    counts: list[int] = []
    for i in range(_LOGIN_TREND_DAYS):
        d = start + timedelta(days=i)
        labels.append(d.strftime("%m-%d"))
        counts.append(by_day.get(d, 0))
    return labels, counts


async def _user_status_breakdown(session: AsyncSession) -> list[dict[str, object]]:
    """按状态分组的用户数；返回 ECharts pie 格式 [{name, value}, ...]。"""
    stmt = (
        select(User.status, func.count().label("cnt"))
        .where(col(User.deleted_at).is_(None))
        .group_by(col(User.status))
    )
    result = await session.execute(stmt)

    label_map = {
        UserStatus.ACTIVE: "启用",
        UserStatus.DISABLED: "禁用",
        UserStatus.LOCKED: "锁定",
    }
    return [{"name": label_map[row.status], "value": row.cnt} for row in result]


async def _latest_notices(session: AsyncSession, limit: int = 5) -> list[Notice]:
    """最新 5 条已发布公告，按 publish_at (NULL 最后) + created_at 倒序。"""
    stmt = (
        select(Notice)
        .where(
            col(Notice.deleted_at).is_(None),
            Notice.status == NoticeStatus.PUBLISHED,
        )
        .order_by(
            col(Notice.publish_at).desc().nulls_last(),
            col(Notice.created_at).desc(),
        )
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


@router.get("/", name="admin.dashboard")
async def dashboard(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    """渲染首页：统计卡片 + 登录趋势 + 状态分布 + 最新公告。"""
    user_count = (
        await session.execute(
            select(func.count()).select_from(User).where(col(User.deleted_at).is_(None))
        )
    ).scalar_one()
    role_count = (
        await session.execute(
            select(func.count()).select_from(Role).where(col(Role.deleted_at).is_(None))
        )
    ).scalar_one()
    menu_count = (
        await session.execute(
            select(func.count()).select_from(Menu).where(col(Menu.deleted_at).is_(None))
        )
    ).scalar_one()
    notice_count = (
        await session.execute(
            select(func.count())
            .select_from(Notice)
            .where(
                col(Notice.deleted_at).is_(None),
                Notice.status == NoticeStatus.PUBLISHED,
            )
        )
    ).scalar_one()

    trend_labels, trend_counts = await _login_trend(session)
    status_pie = await _user_status_breakdown(session)
    latest_notices = await _latest_notices(session)

    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        {
            "current_user": current,
            "stats": {
                "user_count": user_count,
                "role_count": role_count,
                "menu_count": menu_count,
                "notice_count": notice_count,
            },
            "trend_labels": trend_labels,
            "trend_counts": trend_counts,
            "status_pie": status_pie,
            "latest_notices": latest_notices,
        },
    )
