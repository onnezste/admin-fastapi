"""Role API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.role import RoleStatus


class RoleCreate(BaseModel):
    """新增角色入参。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_\-]*$",
        description="角色标识；小写字母开头，只含小写字母/数字/_/-",
    )
    name: str = Field(min_length=1, max_length=64, description="角色显示名")
    description: str | None = Field(default=None, max_length=255)
    status: RoleStatus = Field(default=RoleStatus.ACTIVE)
    sort_order: int = Field(default=0, description="排序权重；小数字靠前")


class RoleUpdate(BaseModel):
    """更新角色入参；code 创建后不可改，同 username 原则。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    status: RoleStatus | None = Field(default=None)
    sort_order: int | None = Field(default=None)


class RoleOut(BaseModel):
    """角色详情出参。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str | None
    status: RoleStatus
    sort_order: int
    created_at: datetime
    updated_at: datetime


class RoleListResponse(BaseModel):
    """分页列表出参。"""

    items: list[RoleOut]
    total: int
    offset: int
    limit: int
