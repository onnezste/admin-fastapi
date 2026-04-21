"""审计日志表 ORM 映射。

记录关键操作留痕：登录 / 改密 / 用户 CRUD / 角色授权 等。
设计：**仅追加**——业务代码不允许更新或删除审计记录；
软删字段 deleted_at 保留但永不赋值，便于统一用 AuditedModel 基类。
"""

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Text
from sqlmodel import Field, SQLModel


class AuditLog(SQLModel, table=True):
    """审计日志条目。"""

    __tablename__ = "audit_logs"

    id: int | None = Field(
        default=None,
        primary_key=True,
        sa_type=BigInteger,
        description="自增主键",
    )
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]
        index=True,
        description="事件时间（UTC）",
    )
    actor_user_id: int | None = Field(
        default=None,
        foreign_key="users.id",
        sa_type=BigInteger,
        index=True,
        description="操作者 user_id；未登录事件（如登录失败）为 NULL",
    )
    actor_username: str | None = Field(
        default=None,
        max_length=64,
        description="操作者用户名快照；即便用户被删除仍可追溯",
    )
    action: str = Field(
        max_length=64,
        index=True,
        description="动作代码，形如 login.success / user.create / role.assign",
    )
    target_type: str | None = Field(
        default=None,
        max_length=32,
        description="目标类型：user / role / menu / ...；空表示无对象动作",
    )
    target_id: int | None = Field(
        default=None,
        sa_type=BigInteger,
        index=True,
        description="目标对象主键；空表示无对象动作",
    )
    ip: str | None = Field(
        default=None,
        max_length=45,
        description="发起请求 IP；IPv4 / IPv6 文本",
    )
    user_agent: str | None = Field(
        default=None,
        max_length=255,
        description="User-Agent 截断到 255 字符",
    )
    meta: dict | None = Field(  # type: ignore[type-arg]
        default=None,
        sa_type=JSON,
        description="动作自定义结构化元数据；按动作不同 schema 不同",
    )
    detail: str | None = Field(
        default=None,
        sa_type=Text,
        description="人类可读补充说明；可为空",
    )
