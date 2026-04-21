"""菜单/权限节点表 ORM 映射。

设计：菜单 + 按钮合一。`type` 区分三类节点：
- directory（目录）：左侧栏的一级折叠项，无路由，只用于分组；
- menu（菜单）：可点击跳转的页面，有 path 与 component；
- button（按钮）：页内操作（新增/编辑/删除/导出），不显示在菜单树里，
  但参与权限判断（前端按 `v-has="code"` 决定按钮可见性）。

权限判断直接用 Menu 表的 `code` 字段作为 Casbin 的 obj；无需额外 Permission 表。
"""

from enum import IntEnum

from sqlalchemy import BigInteger
from sqlmodel import Field

from app.models.base import AuditedModel


class MenuType(IntEnum):
    """菜单节点类型。"""

    DIRECTORY = 0  # 目录：只分组，不可点
    MENU = 1  # 菜单：可点击跳转的页面
    BUTTON = 2  # 按钮：页内操作，用于权限细粒度


class MenuStatus(IntEnum):
    """菜单状态枚举。"""

    DISABLED = 0  # 禁用（前端隐藏、后端拒绝）
    ACTIVE = 1  # 启用


class Menu(AuditedModel, table=True):
    """菜单 / 权限节点。

    - `code` 作为权限标识（如 "system:user:list"），全局唯一；
    - 树结构通过 `parent_id` 自关联；根节点 parent_id 为 NULL；
    - 按钮节点的 `parent_id` 通常指向对应菜单，表达"这个页面上的这个动作"。
    """

    __tablename__ = "menus"

    parent_id: int | None = Field(
        default=None,
        foreign_key="menus.id",
        sa_type=BigInteger,
        index=True,
        description="父节点 ID；根节点为 NULL",
    )
    code: str = Field(
        min_length=1,
        max_length=128,
        unique=True,
        index=True,
        description="权限标识；用冒号分层（如 system:user:list）；代码据此判权",
    )
    name: str = Field(
        max_length=64,
        description="节点显示名；中文，用于菜单树展示",
    )
    type: MenuType = Field(
        default=MenuType.MENU,
        index=True,
        description="节点类型：0=目录 / 1=菜单 / 2=按钮",
    )
    path: str | None = Field(
        default=None,
        max_length=255,
        description="前端路由路径；type=menu 才有意义",
    )
    component: str | None = Field(
        default=None,
        max_length=255,
        description="前端组件路径（SSR 模板路径或 SPA 组件名）",
    )
    icon: str | None = Field(
        default=None,
        max_length=64,
        description="图标名称（Lucide / Tabler 图标集的 key）",
    )
    sort_order: int = Field(
        default=0,
        description="同级排序权重；数字越小越靠前",
    )
    visible: bool = Field(
        default=True,
        description="是否在侧边栏展示；按钮类型恒为 False",
    )
    status: MenuStatus = Field(
        default=MenuStatus.ACTIVE,
        index=True,
        description="节点状态：0=禁用 / 1=启用",
    )
