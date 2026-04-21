"""鉴权相关的 Pydantic 请求/响应 schema。"""

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    """登录入参：仅含用户名 + 密码。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=3, max_length=32, description="登录用户名")
    password: str = Field(min_length=1, max_length=200, description="登录密码（明文）")


class TokenPair(BaseModel):
    """登录 / 刷新返回：双 token + 过期提示。"""

    access_token: str = Field(description="访问令牌；置于 HttpOnly Cookie 自动发送")
    refresh_token: str = Field(description="刷新令牌；仅用于换取新 access token")
    token_type: str = Field(default="Bearer", description="token 类型，固定 Bearer")
    expires_in: int = Field(description="access token 过期前剩余秒数")


class CurrentUserResponse(BaseModel):
    """/auth/me 响应：返回调用者的基本档案。"""

    id: int = Field(description="用户 ID")
    username: str = Field(description="用户名")
    real_name: str | None = Field(default=None, description="真实姓名")
    nickname: str | None = Field(default=None, description="昵称")
    email: str | None = Field(default=None, description="邮箱")
    avatar_url: str | None = Field(default=None, description="头像 URL")


class ForgotPasswordRequest(BaseModel):
    """忘记密码申请：传邮箱（user / member 共用）。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=128, description="注册邮箱")


class ResetPasswordRequest(BaseModel):
    """用 token 重置密码。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    token: str = Field(min_length=16, max_length=200, description="邮件里的重置 token")
    new_password: str = Field(min_length=8, max_length=200, description="新密码")
