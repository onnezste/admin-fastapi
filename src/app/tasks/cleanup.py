"""周期性维护任务：过期数据清理、缓存预热等。

所有任务带 `schedule` label，会被 `app.tasks.scheduler` 自动挑出。
cron 语法由 `pycron` 解析（taskiq 自带），5 位标准 cron。

注意时区：cron 默认按 worker 所在时区（容器里一般 UTC）。
如需 Asia/Shanghai，在 Dockerfile 里设 `TZ=Asia/Shanghai` 即可。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import delete
from sqlmodel import col

from app.core.db import get_session_factory
from app.models.audit_log import AuditLog
from app.models.password_reset_token import PasswordResetToken
from app.tasks.broker import broker

logger = structlog.get_logger(__name__)


# 每小时整点：清理过期 password_reset_tokens（expires_at < now）
@broker.task(
    task_name="cleanup.expired_reset_tokens",
    schedule=[{"cron": "0 * * * *"}],
)
async def cleanup_expired_reset_tokens() -> int:
    """删除已过期的密码重置 token；返回清理行数。"""
    factory = get_session_factory()
    async with factory() as session:
        stmt = delete(PasswordResetToken).where(
            col(PasswordResetToken.expires_at) < datetime.now(UTC),
        )
        result = await session.execute(stmt)
        await session.commit()
        deleted = int(getattr(result, "rowcount", 0) or 0)
    logger.info("cleanup.reset_tokens", deleted=deleted)
    return deleted


# 每天 03:30：归档 90 天前审计日志（此处示例直接删；生产可改导出到冷存）
@broker.task(
    task_name="cleanup.old_audit_logs",
    schedule=[{"cron": "30 3 * * *"}],
)
async def cleanup_old_audit_logs(keep_days: int = 90) -> int:
    """删除 `keep_days` 天前的审计日志；返回清理行数。"""
    cutoff = datetime.now(UTC) - timedelta(days=keep_days)
    factory = get_session_factory()
    async with factory() as session:
        stmt = delete(AuditLog).where(col(AuditLog.created_at) < cutoff)
        result = await session.execute(stmt)
        await session.commit()
        deleted = int(getattr(result, "rowcount", 0) or 0)
    logger.info("cleanup.audit_logs", deleted=deleted, keep_days=keep_days)
    return deleted


__all__ = ["cleanup_expired_reset_tokens", "cleanup_old_audit_logs"]
