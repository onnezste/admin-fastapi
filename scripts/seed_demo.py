"""生成演示数据：后台用户 / C 端会员 / 公告 / 审计 / OAuth 绑定。

**⚠️ 不要在生产跑**：这会造数据污染。适合本地 dev 演示 / QA 联调 / 做报表密度测试。

幂等策略：每类对象按"当前 DB 里已有的 demo 行数是否 < 目标数"判断是否追加。
可反复运行，总量稳定在目标值（默认 30 users / 200 members / 20 notices / 500 audit）。

运行：
    make seed-demo                    # 默认量级
    DEMO_USERS=100 make seed-demo     # 环境变量覆盖
"""

from __future__ import annotations

import asyncio
import os
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

# src/ 布局让 app 可导入
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from faker import Faker
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, func, select

from app.core.db import dispose_engine, get_session_factory
from app.core.security import hash_password
from app.models.audit_log import AuditLog
from app.models.member import Member, MemberGender, MemberSource, MemberStatus
from app.models.member_level import MemberLevel
from app.models.notice import Notice, NoticeStatus
from app.models.role import Role
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.rbac import dispose_enforcer, rebuild_policies_from_db

# 中英 locale 混搭：既有中文昵称又有英文邮箱；更像真实数据
_fake_zh = Faker("zh_CN")
_fake_en = Faker("en_US")

# 可调量级
_TARGET_USERS = int(os.environ.get("DEMO_USERS", "30"))
_TARGET_MEMBERS = int(os.environ.get("DEMO_MEMBERS", "200"))
_TARGET_NOTICES = int(os.environ.get("DEMO_NOTICES", "20"))
_TARGET_AUDIT = int(os.environ.get("DEMO_AUDIT", "500"))

# 演示账号统一密码，方便登录体验
_DEMO_PASSWORD = "Demo1234!"  # noqa: S105
_DEMO_HASH = hash_password(_DEMO_PASSWORD)

# 用 "demo_" 前缀识别演示数据，方便后续批量清理
_DEMO_PREFIX = "demo_"


async def _count(session: AsyncSession, stmt) -> int:  # type: ignore[no-untyped-def]
    return int((await session.execute(stmt)).scalar_one())


async def _existing_demo_users(session: AsyncSession) -> int:
    return await _count(
        session,
        select(func.count()).select_from(User).where(col(User.username).like(f"{_DEMO_PREFIX}%")),
    )


async def _existing_demo_members(session: AsyncSession) -> int:
    return await _count(
        session,
        select(func.count())
        .select_from(Member)
        .where(col(Member.username).like(f"{_DEMO_PREFIX}%")),
    )


async def _existing_demo_notices(session: AsyncSession) -> int:
    return await _count(
        session,
        select(func.count()).select_from(Notice).where(col(Notice.title).like("[demo]%")),
    )


async def _existing_demo_audits(session: AsyncSession) -> int:
    return await _count(
        session,
        select(func.count()).select_from(AuditLog).where(col(AuditLog.action).like("demo.%")),
    )


async def _seed_users(session: AsyncSession) -> None:
    have = await _existing_demo_users(session)
    need = max(0, _TARGET_USERS - have)
    if need == 0:
        print(f"  · users 已有 {have} 条，跳过")
        return

    # 拉"operator"角色作为 demo user 默认绑定
    operator_role = (
        await session.execute(select(Role).where(Role.code == "operator"))
    ).scalar_one_or_none()

    for _ in range(need):
        fake = _fake_zh if random.random() < 0.7 else _fake_en
        uname = f"{_DEMO_PREFIX}user_{_fake_en.user_name()}_{random.randint(1000, 9999)}"
        user = User(
            username=uname,
            password_hash=_DEMO_HASH,
            real_name=fake.name(),
            nickname=fake.user_name(),
            email=f"{uname}@demo.example.com",
            phone=_fake_zh.phone_number(),
            status=UserStatus.ACTIVE,
            last_login_at=datetime.now(UTC) - timedelta(days=random.randint(0, 30)),
            last_login_ip=_fake_en.ipv4(),
        )
        session.add(user)
        await session.flush()
        if operator_role and operator_role.id and user.id:
            session.add(UserRole(user_id=user.id, role_id=operator_role.id))
    await session.commit()
    print(f"  + users 新增 {need} 条")


async def _seed_members(session: AsyncSession) -> None:
    have = await _existing_demo_members(session)
    need = max(0, _TARGET_MEMBERS - have)
    if need == 0:
        print(f"  · members 已有 {have} 条，跳过")
        return

    levels = list((await session.execute(select(MemberLevel.id))).scalars().all())

    genders = [MemberGender.MALE, MemberGender.FEMALE, MemberGender.OTHER, MemberGender.UNKNOWN]
    sources = [MemberSource.WEB, MemberSource.H5, MemberSource.WECHAT, MemberSource.ANDROID]
    statuses = [MemberStatus.ACTIVE] * 9 + [MemberStatus.DISABLED]  # 90% 活跃

    for _ in range(need):
        fake = _fake_zh if random.random() < 0.8 else _fake_en
        uname = f"{_DEMO_PREFIX}m_{_fake_en.user_name()}_{random.randint(10000, 99999)}"
        member = Member(
            username=uname,
            mobile=_fake_zh.phone_number(),
            email=f"{uname}@demo.example.com",
            password_hash=_DEMO_HASH,
            nickname=fake.name(),
            gender=random.choice(genders),
            birthday=_fake_en.date_of_birth(minimum_age=18, maximum_age=65),
            bio=fake.sentence(nb_words=10)[:240],
            level_id=random.choice(levels) if levels else None,
            points=random.randint(0, 50000),
            status=random.choice(statuses),
            source=random.choice(sources),
            registered_at=datetime.now(UTC) - timedelta(days=random.randint(0, 365)),
            last_login_at=datetime.now(UTC) - timedelta(days=random.randint(0, 60)),
            last_login_ip=_fake_en.ipv4(),
        )
        session.add(member)
    await session.commit()
    print(f"  + members 新增 {need} 条")


async def _seed_notices(session: AsyncSession) -> None:
    have = await _existing_demo_notices(session)
    need = max(0, _TARGET_NOTICES - have)
    if need == 0:
        print(f"  · notices 已有 {have} 条，跳过")
        return

    statuses = [NoticeStatus.PUBLISHED] * 7 + [
        NoticeStatus.DRAFT,
        NoticeStatus.ARCHIVED,
        NoticeStatus.DRAFT,
    ]

    for _ in range(need):
        fake = _fake_zh
        notice = Notice(
            title=f"[demo] {fake.sentence(nb_words=6)[:80]}",
            summary=fake.sentence(nb_words=12)[:200],
            content="\n\n".join(fake.paragraphs(nb=3)),
            status=random.choice(statuses),
            publish_at=datetime.now(UTC) - timedelta(days=random.randint(0, 90)),
            view_count=random.randint(0, 5000),
        )
        session.add(notice)
    await session.commit()
    print(f"  + notices 新增 {need} 条")


async def _seed_audit_logs(session: AsyncSession) -> None:
    have = await _existing_demo_audits(session)
    need = max(0, _TARGET_AUDIT - have)
    if need == 0:
        print(f"  · audit_logs 已有 {have} 条，跳过")
        return

    actions = [
        "demo.login.success",
        "demo.login.failure",
        "demo.user.update",
        "demo.role.assign",
        "demo.config.change",
    ]
    demo_users = list(
        (
            await session.execute(
                select(User.id, User.username).where(col(User.username).like(f"{_DEMO_PREFIX}%"))
            )
        ).all()
    )
    if not demo_users:
        print("  · 没有 demo users 可关联，跳过 audit")
        return

    for _ in range(need):
        action = random.choice(actions)
        row = random.choice(demo_users)
        ts = datetime.now(UTC) - timedelta(
            days=random.randint(0, 30),
            hours=random.randint(0, 23),
            minutes=random.randint(0, 59),
        )
        session.add(
            AuditLog(
                created_at=ts,
                action=action,
                actor_user_id=row[0],
                actor_username=row[1],
                ip=_fake_en.ipv4(),
                user_agent=_fake_en.user_agent()[:255],
                detail=None,
            )
        )
    await session.commit()
    print(f"  + audit_logs 新增 {need} 条")


async def main() -> None:
    print("🎭 生成演示数据（这些数据不要上生产）...")
    print(
        f"   目标量级：users={_TARGET_USERS} members={_TARGET_MEMBERS} "
        f"notices={_TARGET_NOTICES} audit={_TARGET_AUDIT}"
    )
    print(f"   演示账号统一密码：{_DEMO_PASSWORD}")
    print()

    factory = get_session_factory()
    async with factory() as session:
        print("👤 后台 demo users：")
        await _seed_users(session)
        print("🧑 C 端 demo members：")
        await _seed_members(session)
        print("📢 demo notices：")
        await _seed_notices(session)
        print("📋 demo audit logs：")
        await _seed_audit_logs(session)
        print()
        print("🔄 同步 Casbin policy（新增 UserRole 需要重建）…")
        await rebuild_policies_from_db(session)

    await dispose_enforcer()
    await dispose_engine()
    print("✅ 演示数据就绪。清理 SQL：")
    print("   DELETE FROM user_roles")
    print("     WHERE user_id IN (SELECT id FROM users WHERE username LIKE 'demo_%');")
    print("   DELETE FROM users WHERE username LIKE 'demo_%';")
    print("   DELETE FROM members WHERE username LIKE 'demo_%';")
    print("   DELETE FROM notices WHERE title LIKE '[demo]%';")
    print("   DELETE FROM audit_logs WHERE action LIKE 'demo.%';")


if __name__ == "__main__":
    asyncio.run(main())
