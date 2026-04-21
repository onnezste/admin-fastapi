"""账号中心业务编排：当前用户的改密与个人档案更新。

这些操作与 services/user.py 的"管理员操作他人"区分开来：
- 参数语义不同（要老密码）；
- 访问控制不同（当前用户本人，不走 system:user 权限检查）。
"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.me import PasswordChangeRequest, ProfileUpdateRequest


class AccountError(Exception):
    """账号自管业务异常基类。"""


class WrongOldPasswordError(AccountError):
    """改密时老密码校验失败。"""

    def __init__(self) -> None:
        super().__init__("当前密码不正确")


class SamePasswordError(AccountError):
    """新密码与旧密码一致；强制要求修改。"""

    def __init__(self) -> None:
        super().__init__("新密码不能与当前密码相同")


async def update_profile(
    session: AsyncSession,
    user: User,
    payload: ProfileUpdateRequest,
) -> User:
    """更新登录用户自己的档案字段。"""
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(user, field, value)
    user.updated_by_id = user.id  # 自己改自己
    session.add(user)
    await session.flush()
    return user


async def change_password(
    session: AsyncSession,
    user: User,
    payload: PasswordChangeRequest,
) -> None:
    """改密：老密码校验 → 新老不同 → 哈希 → 写入。"""
    if not verify_password(payload.old_password, user.password_hash):
        raise WrongOldPasswordError
    if verify_password(payload.new_password, user.password_hash):
        raise SamePasswordError

    user.password_hash = hash_password(payload.new_password)
    user.password_changed_at = datetime.now(UTC)
    user.updated_by_id = user.id
    session.add(user)
    await session.flush()
