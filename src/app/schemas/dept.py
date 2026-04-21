"""Dept API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.dept import DeptStatus


class DeptCreate(BaseModel):
    """新增部门入参。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_\-]*$",
        description="部门标识；小写字母开头",
    )
    name: str = Field(min_length=1, max_length=64)
    parent_id: int | None = Field(default=None)
    leader_user_id: int | None = Field(default=None)
    phone: str | None = Field(default=None, max_length=20)
    email: EmailStr | None = Field(default=None)
    sort_order: int = Field(default=0)
    status: DeptStatus = Field(default=DeptStatus.ACTIVE)


class DeptUpdate(BaseModel):
    """更新入参；code 不允许改。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=64)
    parent_id: int | None = Field(default=None, description="传 0 表示改为根节点")
    leader_user_id: int | None = Field(default=None)
    phone: str | None = Field(default=None, max_length=20)
    email: EmailStr | None = Field(default=None)
    sort_order: int | None = Field(default=None)
    status: DeptStatus | None = Field(default=None)


class DeptOut(BaseModel):
    """部门详情出参。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    code: str
    name: str
    leader_user_id: int | None
    phone: str | None
    email: str | None
    sort_order: int
    status: DeptStatus
    created_at: datetime
    updated_at: datetime
