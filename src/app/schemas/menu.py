"""Menu API 入参/出参 schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.menu import MenuStatus, MenuType


class MenuCreate(BaseModel):
    """新增菜单入参。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9:_\-]*$",
        description="权限标识；冒号分层（如 system:user:list）",
    )
    name: str = Field(min_length=1, max_length=64, description="节点显示名")
    type: MenuType = Field(default=MenuType.MENU, description="节点类型")
    parent_id: int | None = Field(default=None, description="父节点 ID；根节点为 None")
    path: str | None = Field(default=None, max_length=255)
    component: str | None = Field(default=None, max_length=255)
    icon: str | None = Field(default=None, max_length=64)
    sort_order: int = Field(default=0)
    visible: bool = Field(default=True)
    status: MenuStatus = Field(default=MenuStatus.ACTIVE)


class MenuUpdate(BaseModel):
    """更新菜单入参；code 不允许修改（保持权限标识稳定）。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=64)
    type: MenuType | None = Field(default=None)
    parent_id: int | None = Field(default=None, description="传 0 表示改回根节点")
    path: str | None = Field(default=None, max_length=255)
    component: str | None = Field(default=None, max_length=255)
    icon: str | None = Field(default=None, max_length=64)
    sort_order: int | None = Field(default=None)
    visible: bool | None = Field(default=None)
    status: MenuStatus | None = Field(default=None)


class MenuOut(BaseModel):
    """菜单详情出参。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    code: str
    name: str
    type: MenuType
    path: str | None
    component: str | None
    icon: str | None
    sort_order: int
    visible: bool
    status: MenuStatus
    created_at: datetime
    updated_at: datetime


class MenuTreeNode(BaseModel):
    """菜单树节点；递归含 children。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    code: str
    name: str
    type: MenuType
    path: str | None
    icon: str | None
    sort_order: int
    visible: bool
    status: MenuStatus
    children: list["MenuTreeNode"] = Field(default_factory=list)
