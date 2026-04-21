"""审计日志服务：统一写 audit_logs 的入口。

设计：
- 仅追加，不更新不删除；
- `log()` 写入但不 commit，由调用方的业务事务一起 commit；
  若业务回滚，审计也一起回滚——保持"没做成的事就不写日志"的一致性；
  唯一例外是登录失败：需要独立 commit，见 `log_independent()`。
- 动作代码采用 "领域.行为" 格式（如 login.failure / user.create）。
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session_factory
from app.models.audit_log import AuditLog


async def log(
    session: AsyncSession,
    action: str,
    *,
    actor_user_id: int | None = None,
    actor_username: str | None = None,
    target_type: str | None = None,
    target_id: int | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    meta: dict[str, Any] | None = None,
    detail: str | None = None,
) -> AuditLog:
    """在传入 session 里写一条审计记录；与调用方业务同生共死。"""
    entry = AuditLog(
        created_at=datetime.now(UTC),
        action=action,
        actor_user_id=actor_user_id,
        actor_username=actor_username,
        target_type=target_type,
        target_id=target_id,
        ip=ip,
        user_agent=(user_agent or "")[:255] or None,
        meta=meta,
        detail=detail,
    )
    session.add(entry)
    await session.flush()
    return entry


async def log_independent(
    action: str,
    *,
    actor_user_id: int | None = None,
    actor_username: str | None = None,
    target_type: str | None = None,
    target_id: int | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    meta: dict[str, Any] | None = None,
    detail: str | None = None,
) -> None:
    """在独立 session 里写审计并立即 commit。

    **用于登录失败等需要独立于主事务的场景**：登录失败本身会抛 HTTPException
    回滚主事务，但我们仍然要留下失败痕迹（安全审计刚需）。
    """
    factory = get_session_factory()
    async with factory() as indep:
        await log(
            indep,
            action,
            actor_user_id=actor_user_id,
            actor_username=actor_username,
            target_type=target_type,
            target_id=target_id,
            ip=ip,
            user_agent=user_agent,
            meta=meta,
            detail=detail,
        )
        await indep.commit()
