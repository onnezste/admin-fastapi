"""C 端会员表 ORM 映射。

与后台 `User` 是两张完全独立的表（权限边界 + 数据隔离）：
- Member 登录走另一套 JWT（Cookie 名 `member_access_token`）；
- Member 的 id 不与 User 的 id 互通，互相不感知对方存在；
- 删除 / 封禁 / 审计都独立。

字段取舍说明：
- `mobile` 与 `email` 任一唯一即可登录；国内场景手机号为主；
- `password_hash` 可 NULL：为后续 OAuth（微信 / Google）登录的"免密"账号留口；
- `birthday` 仅为日期；`gender` 用 0=未知 / 1/2/3 便于未来扩展；
- `points` 只存当前余额，变更流水另表（v2 再加）。
"""

from datetime import UTC, date, datetime
from enum import IntEnum

from sqlalchemy import BigInteger, Date, DateTime
from sqlmodel import Field

from app.models.base import AuditedModel


def _utcnow() -> datetime:
    """注册时间默认值；独立函数便于测试 freeze。"""
    return datetime.now(UTC)


class MemberStatus(IntEnum):
    """会员状态。"""

    DISABLED = 0  # 管理员停用
    ACTIVE = 1  # 正常
    LOCKED = 2  # 锁定（风控或密码多次错误）


class MemberGender(IntEnum):
    """会员性别。"""

    UNKNOWN = 0
    MALE = 1
    FEMALE = 2
    OTHER = 3


class MemberSource(IntEnum):
    """注册来源（用于分渠道统计）。"""

    WEB = 1  # 网页注册
    H5 = 2  # 移动 Web
    IOS = 3
    ANDROID = 4
    WECHAT = 5  # 微信小程序
    IMPORT = 9  # 后台批量导入


class Member(AuditedModel, table=True):
    """C 端会员。"""

    __tablename__ = "members"

    # ---- 登录标识（三选一至少有一个；同时维护唯一约束） ----
    username: str | None = Field(
        default=None,
        min_length=3,
        max_length=32,
        unique=True,
        index=True,
        description="用户名；可选；一旦设置即不可改，3-32 字符",
    )
    mobile: str | None = Field(
        default=None,
        max_length=20,
        unique=True,
        index=True,
        description="手机号；E.164 或国内 11 位；作为主登录标识",
    )
    email: str | None = Field(
        default=None,
        max_length=128,
        unique=True,
        index=True,
        description="邮箱；可作备用登录 + 接收通知",
    )
    # ---- 凭证 ----
    password_hash: str | None = Field(
        default=None,
        max_length=255,
        description="argon2id 哈希；纯 OAuth 账号可为空",
    )
    # ---- 资料 ----
    nickname: str | None = Field(
        default=None,
        max_length=64,
        description="昵称；展示用；注册时从手机号生成默认值",
    )
    avatar_url: str | None = Field(
        default=None,
        max_length=255,
        description="头像 URL；本地 /uploads/avatar/... 或 CDN 外链",
    )
    gender: MemberGender = Field(
        default=MemberGender.UNKNOWN,
        description="性别：0=未知 / 1=男 / 2=女 / 3=其他",
    )
    birthday: date | None = Field(
        default=None,
        sa_type=Date(),  # type: ignore[call-overload]
        description="生日；仅日期；用于运营活动",
    )
    bio: str | None = Field(
        default=None,
        max_length=255,
        description="个性签名",
    )
    # ---- 会员体系 ----
    level_id: int | None = Field(
        default=None,
        foreign_key="member_levels.id",
        sa_type=BigInteger,
        index=True,
        description="会员等级 ID；NULL 代表默认最低等级",
    )
    points: int = Field(
        default=0,
        ge=0,
        description="积分余额；变更请走流水表，不要直接 UPDATE",
    )
    # ---- 生命周期 ----
    status: MemberStatus = Field(
        default=MemberStatus.ACTIVE,
        index=True,
        description="状态：0=禁用 / 1=启用 / 2=锁定",
    )
    source: MemberSource = Field(
        default=MemberSource.WEB,
        description="注册来源；用于统计",
    )
    registered_at: datetime = Field(
        default_factory=_utcnow,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="注册时间（UTC）",
    )
    last_login_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="最近一次登录时间（UTC）",
    )
    last_login_ip: str | None = Field(
        default=None,
        max_length=45,
        description="最近一次登录 IP",
    )
    password_changed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        description="密码最后修改时间",
    )
