"""结构化数据审计：before/after diff 写入 audit_logs.meta。"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.audit_log import AuditLog
from app.schemas.user import UserCreate, UserUpdate
from app.services import user as user_service
from app.services.audit_diff import snapshot


def _get_action_logs(rows: list[AuditLog], action: str) -> list[AuditLog]:
    return [r for r in rows if r.action == action]


async def _latest_logs(db_session: AsyncSession) -> list[AuditLog]:
    stmt = select(AuditLog).order_by(col(AuditLog.id).desc()).limit(20)
    return list((await db_session.execute(stmt)).scalars().all())


async def test_user_create_writes_before_null_after_snapshot(
    db_session: AsyncSession,
) -> None:
    user = await user_service.create_user(
        db_session,
        UserCreate(username="diff_new_user", password="Passw0rd123!"),
    )
    await db_session.commit()

    logs = _get_action_logs(await _latest_logs(db_session), "user.create")
    assert logs, "expected user.create audit"
    meta = logs[0].meta or {}
    assert meta["before"] is None
    assert meta["after"]["username"] == "diff_new_user"
    # 敏感字段不进 audit
    assert "password_hash" not in meta["after"]
    # changes 列出关键字段
    change_fields = {c["field"] for c in meta["changes"]}
    assert "username" in change_fields
    assert user.id is not None


async def test_user_update_records_only_changed_fields(
    db_session: AsyncSession,
) -> None:
    user = await user_service.create_user(
        db_session,
        UserCreate(username="diff_upd_user", password="Passw0rd123!"),
    )
    await db_session.commit()

    await user_service.update_user(
        db_session,
        user.id or 0,
        UserUpdate(real_name="真实姓名", nickname="昵称"),
    )
    await db_session.commit()

    logs = _get_action_logs(await _latest_logs(db_session), "user.update")
    assert logs
    meta = logs[0].meta or {}
    assert meta["before"]["real_name"] is None
    assert meta["after"]["real_name"] == "真实姓名"
    fields = {c["field"] for c in meta["changes"]}
    # username 未变，不应出现在 changes
    assert "username" not in fields
    # real_name 和 nickname 有变
    assert fields.issuperset({"real_name", "nickname"})


async def test_user_delete_captures_pre_delete_snapshot(
    db_session: AsyncSession,
) -> None:
    user = await user_service.create_user(
        db_session,
        UserCreate(username="diff_del_user", password="Passw0rd123!"),
    )
    await db_session.commit()

    await user_service.delete_user(db_session, user.id or 0)
    await db_session.commit()

    logs = _get_action_logs(await _latest_logs(db_session), "user.delete")
    assert logs
    meta = logs[0].meta or {}
    assert meta["before"]["username"] == "diff_del_user"
    assert meta["before"]["deleted_at"] is None
    assert meta["after"]["deleted_at"] is not None


async def test_snapshot_excludes_sensitive_fields() -> None:
    """snapshot() 对 password_hash 等字段必须过滤。"""
    from app.models.user import User  # noqa: PLC0415

    u = User(
        username="hash_test",
        password_hash="$argon2id$..super_secret..",
    )
    data = snapshot(u)
    assert data is not None
    assert "password_hash" not in data
    assert data["username"] == "hash_test"
