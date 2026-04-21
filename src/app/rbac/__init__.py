"""RBAC 鉴权子系统。

架构：
- `user_roles` / `role_menus` 为业务层源数据（admin 能在界面上编辑）；
- Casbin `casbin_rule` 表为**评估层快照**，在业务层变更时由 `sync` 模块重建；
- 运行时查询走 `Enforcer.enforce(user_id, menu_code, "allow")`。

public API 通过本包重新导出，上层只需 `from app.rbac import ...`。
"""

from app.rbac.enforcer import (
    dispose_enforcer,
    get_enforcer,
)
from app.rbac.sync import rebuild_policies_from_db

__all__ = [
    "dispose_enforcer",
    "get_enforcer",
    "rebuild_policies_from_db",
]
