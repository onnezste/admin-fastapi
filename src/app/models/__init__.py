"""ORM 模型层。

所有表模型继承自 `models/base.py` 中的 mixin，获得统一的审计 + 软删字段。
新增模型后，务必在此包内 `import` 该模块，使 `SQLModel.metadata` 能发现它，
Alembic autogenerate 才能识别新表。
"""

# 导入所有表模型，让 SQLModel.metadata 能发现并供 Alembic autogenerate 使用。
from app.models import (  # noqa: F401
    audit_log,
    config,
    dept,
    dict_item,
    dict_type,
    feature_flag,
    level,
    member,
    member_level,
    member_oauth_identity,
    menu,
    message,
    notice,
    notification_channel,
    password_reset_token,
    position,
    role,
    role_menu,
    user,
    user_role,
)
