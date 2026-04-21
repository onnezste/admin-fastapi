"""会员等级表 ORM 映射。

与后台用户的 `Level`（职级）完全是两回事：这是 C 端会员的消费/活跃等级，
如 V1 普通 / V2 银卡 / V3 金卡 / V4 钻石 等。
"""

from enum import IntEnum

from sqlmodel import Field

from app.models.base import AuditedModel


class MemberLevelStatus(IntEnum):
    """等级状态。"""

    DISABLED = 0  # 禁用：不再作为升级目标，但已有会员保留等级
    ACTIVE = 1  # 启用


class MemberLevel(AuditedModel, table=True):
    """C 端会员等级。

    - `min_points` 用于"达到多少积分自动晋升"规则；v1 仅做字段存储，
      自动升级留给将来的后台任务处理；
    - `discount_rate` 用整数千分位存，100 表示 10% 折扣，避免浮点；
    - `benefits` 留成纯文本字段，展示给会员看（换行即可），v1 不做结构化。
    """

    __tablename__ = "member_levels"

    code: str = Field(
        min_length=1,
        max_length=32,
        unique=True,
        index=True,
        description="等级标识；英文，如 v1 / silver / gold",
    )
    name: str = Field(min_length=1, max_length=32, description="等级显示名")
    description: str | None = Field(
        default=None,
        max_length=255,
        description="等级说明，展示给会员",
    )
    min_points: int = Field(
        default=0,
        ge=0,
        description="达到该等级所需的最小积分（自动升级阈值）",
    )
    discount_rate: int = Field(
        default=1000,
        ge=0,
        le=1000,
        description="折扣（千分位）；1000=不打折，900=九折，0=全免",
    )
    benefits: str | None = Field(
        default=None,
        max_length=1024,
        description="权益清单；自由文本，显示给会员",
    )
    sort_order: int = Field(default=0, description="排序权重；数字越大越高级")
    status: MemberLevelStatus = Field(
        default=MemberLevelStatus.ACTIVE,
        index=True,
        description="状态：0=禁用 / 1=启用",
    )
