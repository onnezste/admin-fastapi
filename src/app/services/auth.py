"""鉴权服务：用户名/密码核对 + 登录审计 + 账号锁定。"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.core.security import (
    clear_failures,
    is_locked,
    record_failure,
    verify_password,
)
from app.models.user import User, UserStatus

_LOCKOUT_SCOPE = "user"


class AuthError(Exception):
    """登录失败基类；API 层映射为 401。"""


class InvalidCredentialsError(AuthError):
    """用户名或密码错误；刻意不区分"找不到用户"与"密码错"以防枚举。"""

    def __init__(self) -> None:
        super().__init__("用户名或密码错误")


class AccountInactiveError(AuthError):
    """账号被停用或锁定。"""

    def __init__(self) -> None:
        super().__init__("账号已停用或锁定")


class AccountLockedError(AuthError):
    """账号被失败锁定；告知剩余解锁时间以便前端展示。"""

    def __init__(self, retry_after_sec: int) -> None:
        minutes = max(1, retry_after_sec // 60)
        super().__init__(f"账号已被临时锁定，请 {minutes} 分钟后再试")
        self.retry_after_sec = retry_after_sec


async def authenticate(
    session: AsyncSession,
    username: str,
    password: str,
    *,
    client_ip: str | None = None,
) -> User:
    """核对用户名 + 密码；成功记一次登录审计并返回 User。

    - 账号当前被锁 → AccountLockedError（告知剩余秒数）；
    - 找不到用户 / 密码错 → 失败计数 +1；阈值到就加锁；
    - 用户被停用/锁定（DB 层）→ AccountInactiveError；
    - 成功：写 last_login_at + last_login_ip，清零失败计数。
    """
    ttl = await is_locked(_LOCKOUT_SCOPE, username)
    if ttl > 0:
        raise AccountLockedError(ttl)

    stmt = select(User).where(
        User.username == username,
        col(User.deleted_at).is_(None),
    )
    user = (await session.execute(stmt)).scalar_one_or_none()
    if user is None:
        await record_failure(_LOCKOUT_SCOPE, username)
        raise InvalidCredentialsError
    if not verify_password(password, user.password_hash):
        await record_failure(_LOCKOUT_SCOPE, username)
        raise InvalidCredentialsError
    if user.status != UserStatus.ACTIVE:
        raise AccountInactiveError

    await clear_failures(_LOCKOUT_SCOPE, username)
    user.last_login_at = datetime.now(UTC)
    user.last_login_ip = client_ip
    session.add(user)
    return user
