"""C 端会员鉴权相关 schema：注册 / 登录 / 改密 / 自身档案。

与后台用户的 `schemas/auth.py` 区分：
- 登录标识支持 **username / mobile / email** 任一；
- 密码强度策略与后台共用；
- 返回的 TokenPair 结构相同但会塞 `scope=member` 以区分。
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.member import MemberGender, MemberStatus


class MemberRegisterRequest(BaseModel):
    """会员注册：用户名 / 手机号 / 邮箱 三选一 + 密码。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    username: str | None = Field(default=None, min_length=3, max_length=32)
    mobile: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=128)
    password: str = Field(min_length=8, max_length=200)
    nickname: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _require_identifier(self) -> "MemberRegisterRequest":
        if not (self.username or self.mobile or self.email):
            raise ValueError("需要提供 用户名 / 手机号 / 邮箱 中的至少一项")
        return self


class MemberLoginRequest(BaseModel):
    """会员登录：login 字段既可填用户名、手机号，也可填邮箱。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    login: str = Field(min_length=1, max_length=128, description="用户名 / 手机号 / 邮箱")
    password: str = Field(min_length=1, max_length=200)


class MemberTokenPair(BaseModel):
    """会员登录返回：双 token + 过期秒数。"""

    access_token: str
    refresh_token: str
    token_type: str = Field(default="Bearer")
    expires_in: int = Field(description="access token 过期前剩余秒数")


class MemberPasswordChangeRequest(BaseModel):
    """会员自助改密。"""

    old_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)
    confirm_password: str = Field(min_length=8, max_length=200)

    @model_validator(mode="after")
    def _match(self) -> "MemberPasswordChangeRequest":
        if self.new_password != self.confirm_password:
            raise ValueError("两次新密码不一致")
        return self


class MemberProfileUpdateRequest(BaseModel):
    """会员自助改资料（有限字段；等级 / 积分 / 状态 不允许自己改）。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    nickname: str | None = Field(default=None, max_length=64)
    avatar_url: str | None = Field(default=None, max_length=255)
    gender: MemberGender | None = Field(default=None)
    birthday: date | None = Field(default=None)
    bio: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=128)


class MemberMeResponse(BaseModel):
    """GET /member-auth/me：当前会员的档案信息。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str | None
    mobile: str | None
    email: str | None
    nickname: str | None
    avatar_url: str | None
    gender: MemberGender
    birthday: date | None
    bio: str | None
    level_id: int | None
    points: int
    status: MemberStatus
    registered_at: datetime
    last_login_at: datetime | None
