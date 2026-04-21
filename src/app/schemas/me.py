"""当前登录用户（/me）相关 schema。

与 schemas/user.py 区分：user schema 是管理员操作他人的视角，
me schema 是用户操作自己的视角——字段更窄（不含 status）、校验更严（要老密码）。
"""

from typing import Self

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class ProfileUpdateRequest(BaseModel):
    """更新个人档案；username 与 status 不允许自改。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    real_name: str | None = Field(default=None, max_length=64)
    nickname: str | None = Field(default=None, max_length=64)
    email: EmailStr | None = Field(default=None)
    phone: str | None = Field(default=None, max_length=20)
    avatar_url: str | None = Field(default=None, max_length=255)


class PasswordChangeRequest(BaseModel):
    """改密入参：验证老密码 + 新密码两次输入一致。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    old_password: str = Field(min_length=1, max_length=200, description="当前密码")
    new_password: str = Field(min_length=8, max_length=200, description="新密码；≥ 8 位")
    confirm_password: str = Field(min_length=8, max_length=200, description="再次输入新密码")

    @model_validator(mode="after")
    def _check_confirmation_matches(self) -> Self:
        """新密码与确认密码必须相同；不同则报错，避免改错密码。"""
        if self.new_password != self.confirm_password:
            msg = "两次输入的新密码不一致"
            raise ValueError(msg)
        return self
