"""结构化数据变更审计：把 before / after 快照写进 audit_logs.meta。

两种 API：
- `snapshot(instance)` —— 把 SQLModel 对象转成 JSON 可序列化 dict（敏感字段自动打码）
- `log_change(session, action, *, before, after, target_type, target_id, ...)` ——
  记录一次增删改：算 diff、组装 meta、调用 audit.log

典型用法（在 service 层）：
    async def update_user(session, user_id, payload, *, operator_id):
        user = await get_by_id(...)
        before = snapshot(user)
        # 应用修改
        for k, v in updates.items(): setattr(user, k, v)
        await session.flush()
        await log_change(
            session,
            action="user.update",
            target_type="user",
            target_id=user.id,
            before=before,
            after=snapshot(user),
            actor_user_id=operator_id,
        )
"""

from __future__ import annotations

import datetime as _dt
from enum import Enum
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel

from app.services import audit as audit_service

# 这些字段一律不进审计，避免敏感信息落库两次
_SENSITIVE_FIELDS: frozenset[str] = frozenset(
    {
        "password_hash",
        "password",
        "secret",
        "token",
        "token_hash",
        "jti",
        "api_key",
    },
)


def _serialize_value(v: Any) -> Any:
    """把常见类型转成 JSON 安全值。未识别的走 str()。"""
    if v is None or isinstance(v, bool | int | float | str):
        return v
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, _dt.datetime | _dt.date):
        return v.isoformat()
    if isinstance(v, list | tuple):
        return [_serialize_value(x) for x in v]
    if isinstance(v, dict):
        return {k: _serialize_value(val) for k, val in v.items()}
    return str(v)


def snapshot(instance: SQLModel | None) -> dict[str, Any] | None:
    """把 SQLModel 对象变成 JSON 安全 dict；None 透传 None。

    自动过滤敏感字段（password_hash 等），避免审计日志反而变成泄露面。
    """
    if instance is None:
        return None
    data: dict[str, Any] = {}
    for field in instance.__class__.model_fields:
        if field in _SENSITIVE_FIELDS:
            continue
        data[field] = _serialize_value(getattr(instance, field))
    return data


def _diff(
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """计算"字段 → (old, new)"列表；只收录 **确实改变** 的字段。

    新建（before=None）时，只列出 after 非 None 字段；
    删除（after=None）时，只列出 before 非 None 字段。
    """
    changes: list[dict[str, Any]] = []
    b = before or {}
    a = after or {}
    keys = set(b) | set(a)
    for key in sorted(keys):
        old, new = b.get(key), a.get(key)
        if old == new:
            continue
        if before is None and new is None:
            continue
        if after is None and old is None:
            continue
        changes.append({"field": key, "old": old, "new": new})
    return changes


async def log_change(
    session: AsyncSession,
    action: str,
    *,
    target_type: str,
    target_id: int | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    actor_user_id: int | None = None,
    actor_username: str | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """记录一次数据变更：meta 里放 before / after / changes 三件套。

    extra 可传动作特定的额外信息（比如 reason / source_ip_country 等）。
    """
    changes = _diff(before, after)
    meta: dict[str, Any] = {
        "before": before,
        "after": after,
        "changes": changes,
    }
    if extra:
        meta.update(extra)
    await audit_service.log(
        session,
        action,
        actor_user_id=actor_user_id,
        actor_username=actor_username,
        target_type=target_type,
        target_id=target_id,
        ip=ip,
        user_agent=user_agent,
        meta=meta,
    )
