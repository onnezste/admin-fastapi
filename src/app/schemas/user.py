"""User 相关 API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.user import UserStatus


class UserCreate(BaseModel):
    """新增用户入参。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=3, max_length=32, description="登录用户名；唯一")
    password: str = Field(min_length=8, max_length=200, description="初始密码；≥ 8 位")
    real_name: str | None = Field(default=None, max_length=64, description="真实姓名")
    nickname: str | None = Field(default=None, max_length=64, description="昵称")
    email: EmailStr | None = Field(default=None, description="邮箱")
    phone: str | None = Field(default=None, max_length=20, description="手机号")
    avatar_url: str | None = Field(default=None, max_length=255, description="头像 URL")
    status: UserStatus = Field(default=UserStatus.ACTIVE, description="初始状态；默认启用")
    dept_id: int | None = Field(default=None, description="所属部门 ID")
    position_id: int | None = Field(default=None, description="岗位 ID")
    level_id: int | None = Field(default=None, description="职级 ID")


class UserUpdate(BaseModel):
    """更新用户入参；全部可选，未传字段不改。

    - **不允许**通过 PATCH 改 username（会打乱审计轨迹）；
    - **不允许**通过 PATCH 改 password（改密走独立端点 /users/{id}/password）。
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    real_name: str | None = Field(default=None, max_length=64)
    nickname: str | None = Field(default=None, max_length=64)
    email: EmailStr | None = Field(default=None)
    phone: str | None = Field(default=None, max_length=20)
    avatar_url: str | None = Field(default=None, max_length=255)
    status: UserStatus | None = Field(default=None)
    dept_id: int | None = Field(default=None)
    position_id: int | None = Field(default=None)
    level_id: int | None = Field(default=None)


class UserOut(BaseModel):
    """用户详情出参；不含密码哈希。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    real_name: str | None
    nickname: str | None
    email: str | None
    phone: str | None
    avatar_url: str | None
    status: UserStatus
    dept_id: int | None
    position_id: int | None
    level_id: int | None
    last_login_at: datetime | None
    last_login_ip: str | None
    created_at: datetime
    updated_at: datetime


class UserListResponse(BaseModel):
    """分页列表出参。"""

    items: list[UserOut] = Field(description="当前页用户列表")
    total: int = Field(description="满足筛选条件的总数")
    offset: int = Field(description="本次查询的偏移量")
    limit: int = Field(description="本次查询的每页上限")
