"""Member API 入参 / 出参 schema（后台管理用）。

**这里的 schema 用于后台管理员操作 C 端会员**。C 端自身的注册 / 登录 / 改资料
schema 放在 `schemas/member_auth.py` 里，字段更严格（手机号格式校验等）。
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.member import MemberGender, MemberSource, MemberStatus


class MemberCreate(BaseModel):
    """后台管理员创建会员；至少提供 username / mobile / email 中的一个。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    username: str | None = Field(default=None, min_length=3, max_length=32)
    mobile: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, min_length=8, max_length=200)
    nickname: str | None = Field(default=None, max_length=64)
    avatar_url: str | None = Field(default=None, max_length=255)
    gender: MemberGender = Field(default=MemberGender.UNKNOWN)
    birthday: date | None = Field(default=None)
    bio: str | None = Field(default=None, max_length=255)
    level_id: int | None = Field(default=None)
    points: int = Field(default=0, ge=0)
    status: MemberStatus = Field(default=MemberStatus.ACTIVE)
    source: MemberSource = Field(default=MemberSource.IMPORT)

    @model_validator(mode="after")
    def _require_identifier(self) -> "MemberCreate":
        if not (self.username or self.mobile or self.email):
            raise ValueError("至少需要填写 用户名 / 手机号 / 邮箱 中的一项")
        return self


class MemberUpdate(BaseModel):
    """后台改会员资料；不允许改 username（创建后不可变）。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    mobile: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=128)
    nickname: str | None = Field(default=None, max_length=64)
    avatar_url: str | None = Field(default=None, max_length=255)
    gender: MemberGender | None = Field(default=None)
    birthday: date | None = Field(default=None)
    bio: str | None = Field(default=None, max_length=255)
    level_id: int | None = Field(default=None)
    points: int | None = Field(default=None, ge=0)
    status: MemberStatus | None = Field(default=None)


class MemberPasswordReset(BaseModel):
    """管理员强制重置会员密码。"""

    new_password: str = Field(min_length=8, max_length=200)


class MemberOut(BaseModel):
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
    source: MemberSource
    registered_at: datetime
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MemberListResponse(BaseModel):
    items: list[MemberOut]
    total: int
    offset: int
    limit: int
