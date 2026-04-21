"""Feature Flag 表：运营时开关 + 百分比灰度。

设计：
- 全局开关（enabled=False 整体关闭）+ 按主体灰度（rollout_percent 0-100）；
- rollout 按 `hash(subject_id + code) % 100 < rollout_percent` 判定，稳定而非随机；
- 读多写少，上层服务带 Redis 缓存（60s TTL）避免每次判定都打 DB。
"""

from sqlmodel import Field

from app.models.base import AuditedModel


class FeatureFlag(AuditedModel, table=True):
    """功能开关。

    `code` 是程序中引用的唯一标识；`name` 和 `description` 只为运营看得懂。
    """

    __tablename__ = "feature_flags"

    code: str = Field(
        min_length=1,
        max_length=64,
        unique=True,
        index=True,
        description="功能标识；英文点号分隔，如 auth.oauth_wechat",
    )
    name: str = Field(
        min_length=1,
        max_length=64,
        description="功能名（中文）",
    )
    description: str | None = Field(
        default=None,
        max_length=255,
        description="功能说明；回答'开了之后用户感知是什么'",
    )
    enabled: bool = Field(
        default=False,
        index=True,
        description="总开关；False 时无视 rollout 一律关",
    )
    rollout_percent: int = Field(
        default=100,
        ge=0,
        le=100,
        description="灰度百分比（0-100）；按主体 ID 稳定分配，100=全量",
    )
