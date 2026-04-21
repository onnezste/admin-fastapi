"""Member 业务编排层。

本层只处理**后台管理员**对会员的增删改。C 端会员自身的注册 / 登录 / 改密 /
改资料放在 `services/member_auth.py`。
"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.core.security import hash_password
from app.models.member import Member, MemberStatus
from app.repositories import member as member_repo
from app.schemas.member import MemberCreate, MemberUpdate


class MemberServiceError(Exception):
    """Member 服务层异常基类。"""


class MemberUsernameTakenError(MemberServiceError):
    def __init__(self, username: str) -> None:
        super().__init__(f"用户名 {username!r} 已被占用")


class MemberMobileTakenError(MemberServiceError):
    def __init__(self, mobile: str) -> None:
        super().__init__(f"手机号 {mobile!r} 已被占用")


class MemberEmailTakenError(MemberServiceError):
    def __init__(self, email: str) -> None:
        super().__init__(f"邮箱 {email!r} 已被占用")


class MemberNotFoundError(MemberServiceError):
    def __init__(self, member_id: int) -> None:
        super().__init__(f"会员 {member_id} 不存在")


async def _check_identifiers_unique(
    session: AsyncSession,
    *,
    username: str | None,
    mobile: str | None,
    email: str | None,
    exclude_id: int | None = None,
) -> None:
    """统一校验三种登录标识的唯一性；某项为空则跳过。"""
    if username and await member_repo.username_exists(session, username, exclude_id=exclude_id):
        raise MemberUsernameTakenError(username)
    if mobile and await member_repo.mobile_exists(session, mobile, exclude_id=exclude_id):
        raise MemberMobileTakenError(mobile)
    if email and await member_repo.email_exists(session, email, exclude_id=exclude_id):
        raise MemberEmailTakenError(email)


async def create_member(
    session: AsyncSession,
    payload: MemberCreate,
    *,
    operator_id: int | None = None,
) -> Member:
    """后台创建会员；若 password 为空则留空（后续走找回密码 / OAuth 登录）。"""
    await _check_identifiers_unique(
        session,
        username=payload.username,
        mobile=payload.mobile,
        email=payload.email,
    )
    member = Member(
        username=payload.username,
        mobile=payload.mobile,
        email=payload.email,
        password_hash=hash_password(payload.password) if payload.password else None,
        nickname=payload.nickname,
        avatar_url=payload.avatar_url,
        gender=payload.gender,
        birthday=payload.birthday,
        bio=payload.bio,
        level_id=payload.level_id,
        points=payload.points,
        status=payload.status,
        source=payload.source,
        registered_at=datetime.now(UTC),
        password_changed_at=datetime.now(UTC) if payload.password else None,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(member)
    await session.flush()
    return member


async def update_member(
    session: AsyncSession,
    member_id: int,
    payload: MemberUpdate,
    *,
    operator_id: int | None = None,
) -> Member:
    member = await member_repo.get_by_id(session, member_id)
    if member is None:
        raise MemberNotFoundError(member_id)
    updates = payload.model_dump(exclude_unset=True)
    # 三个登录标识冲突检查
    await _check_identifiers_unique(
        session,
        username=None,  # username 不允许改
        mobile=updates.get("mobile"),
        email=updates.get("email"),
        exclude_id=member_id,
    )
    for field, value in updates.items():
        setattr(member, field, value)
    member.updated_by_id = operator_id
    session.add(member)
    await session.flush()
    return member


async def reset_password(
    session: AsyncSession,
    member_id: int,
    new_password: str,
    *,
    operator_id: int | None = None,
) -> None:
    """管理员强制重置会员密码。"""
    member = await member_repo.get_by_id(session, member_id)
    if member is None:
        raise MemberNotFoundError(member_id)
    member.password_hash = hash_password(new_password)
    member.password_changed_at = datetime.now(UTC)
    member.updated_by_id = operator_id
    session.add(member)
    await session.flush()


async def delete_member(
    session: AsyncSession,
    member_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    member = await member_repo.get_by_id(session, member_id)
    if member is None:
        raise MemberNotFoundError(member_id)
    await member_repo.soft_delete(session, member)
    member.updated_by_id = operator_id


async def bulk_set_status(
    session: AsyncSession,
    member_ids: list[int],
    status: MemberStatus,
    *,
    operator_id: int | None = None,
) -> int:
    """批量改会员状态；返回变更条数。"""
    if not member_ids:
        return 0
    stmt = select(Member).where(
        col(Member.id).in_(member_ids),
        col(Member.deleted_at).is_(None),
    )
    members = list((await session.execute(stmt)).scalars().all())
    changed = 0
    for member in members:
        if member.status == status:
            continue
        member.status = status
        member.updated_by_id = operator_id
        session.add(member)
        changed += 1
    if changed:
        await session.flush()
    return changed


async def bulk_delete(
    session: AsyncSession,
    member_ids: list[int],
    *,
    operator_id: int | None = None,
) -> int:
    """批量软删会员；返回删除条数。"""
    if not member_ids:
        return 0
    deleted = 0
    for member_id in member_ids:
        member = await member_repo.get_by_id(session, member_id)
        if member is None:
            continue
        await member_repo.soft_delete(session, member)
        member.updated_by_id = operator_id
        deleted += 1
    return deleted
