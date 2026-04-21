"""C 端会员鉴权服务：注册 / 登录 / 改密。

与后台 `services/auth.py` 的区别：
- 登录标识支持三选一（username / mobile / email），在 repository 层统一匹配；
- 注册只允许 C 端路径走这里，后台管理员建会员走 `services/member.py`；
- Token scope 标 `member`，与后台 user token 区分。
"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    clear_failures,
    hash_password,
    is_locked,
    record_failure,
    verify_password,
)
from app.models.member import Member, MemberSource, MemberStatus
from app.repositories import member as member_repo
from app.schemas.member_auth import (
    MemberPasswordChangeRequest,
    MemberProfileUpdateRequest,
    MemberRegisterRequest,
)
from app.services.member import (
    MemberEmailTakenError,
    MemberMobileTakenError,
    MemberUsernameTakenError,
)

_LOCKOUT_SCOPE = "member"


class MemberAuthError(Exception):
    """会员鉴权失败基类；API 层映射为 401 / 400。"""


class MemberInvalidCredentialsError(MemberAuthError):
    def __init__(self) -> None:
        super().__init__("账号或密码错误")


class MemberAccountInactiveError(MemberAuthError):
    def __init__(self) -> None:
        super().__init__("账号已停用或锁定")


class MemberAccountLockedError(MemberAuthError):
    def __init__(self, retry_after_sec: int) -> None:
        minutes = max(1, retry_after_sec // 60)
        super().__init__(f"账号已被临时锁定，请 {minutes} 分钟后再试")
        self.retry_after_sec = retry_after_sec


class MemberPasswordMismatchError(MemberAuthError):
    def __init__(self) -> None:
        super().__init__("原密码错误")


async def register_member(
    session: AsyncSession,
    payload: MemberRegisterRequest,
    *,
    source: MemberSource = MemberSource.WEB,
    client_ip: str | None = None,
) -> Member:
    """会员自主注册；三种标识唯一性逐一校验。"""
    if payload.username and await member_repo.username_exists(session, payload.username):
        raise MemberUsernameTakenError(payload.username)
    if payload.mobile and await member_repo.mobile_exists(session, payload.mobile):
        raise MemberMobileTakenError(payload.mobile)
    if payload.email and await member_repo.email_exists(session, payload.email):
        raise MemberEmailTakenError(payload.email)

    now = datetime.now(UTC)
    member = Member(
        username=payload.username,
        mobile=payload.mobile,
        email=payload.email,
        password_hash=hash_password(payload.password),
        nickname=payload.nickname or payload.username or payload.mobile or payload.email,
        source=source,
        status=MemberStatus.ACTIVE,
        registered_at=now,
        password_changed_at=now,
        last_login_ip=client_ip,
    )
    session.add(member)
    await session.flush()
    return member


async def authenticate_member(
    session: AsyncSession,
    login: str,
    password: str,
    *,
    client_ip: str | None = None,
) -> Member:
    """会员登录：login 可以是 username / mobile / email。

    - 找不到 / 密码错 → MemberInvalidCredentialsError（不暴露具体原因）；
    - 未设置密码（OAuth 账号）→ 同样拒绝，提示密码错误；
    - 停用 / 锁定 → MemberAccountInactiveError。
    """
    ttl = await is_locked(_LOCKOUT_SCOPE, login)
    if ttl > 0:
        raise MemberAccountLockedError(ttl)

    member = await member_repo.get_by_login(session, login)
    if member is None or not member.password_hash:
        await record_failure(_LOCKOUT_SCOPE, login)
        raise MemberInvalidCredentialsError
    if not verify_password(password, member.password_hash):
        await record_failure(_LOCKOUT_SCOPE, login)
        raise MemberInvalidCredentialsError
    if member.status != MemberStatus.ACTIVE:
        raise MemberAccountInactiveError

    await clear_failures(_LOCKOUT_SCOPE, login)
    member.last_login_at = datetime.now(UTC)
    member.last_login_ip = client_ip
    session.add(member)
    return member


async def change_password(
    session: AsyncSession,
    member: Member,
    payload: MemberPasswordChangeRequest,
) -> None:
    """会员自助改密；需要验证原密码。"""
    if not member.password_hash or not verify_password(payload.old_password, member.password_hash):
        raise MemberPasswordMismatchError
    member.password_hash = hash_password(payload.new_password)
    member.password_changed_at = datetime.now(UTC)
    session.add(member)


async def update_profile(
    session: AsyncSession,
    member: Member,
    payload: MemberProfileUpdateRequest,
) -> Member:
    """会员自助改资料；只允许改有限字段。"""
    updates = payload.model_dump(exclude_unset=True)
    new_email = updates.get("email")
    if (
        new_email
        and new_email != member.email
        and await member_repo.email_exists(session, new_email, exclude_id=member.id)
    ):
        raise MemberEmailTakenError(new_email)
    for field, value in updates.items():
        setattr(member, field, value)
    session.add(member)
    await session.flush()
    return member
