"""应用全局配置。

所有运行时配置通过环境变量或 `.env` 文件加载，由 pydantic-settings 做类型校验。
业务代码只允许通过 `get_settings()` 访问，禁止硬编码密钥、端口、路径。
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置汇总。

    - 字段类型决定校验规则；
    - 含敏感信息的字段用 `SecretStr` 包裹，防止被日志/repr 意外泄露；
    - 读取顺序：环境变量 > .env 文件 > 字段默认值。
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # 允许 .env 含未在此声明的键（如邮件配置后续阶段补）
        case_sensitive=False,
    )

    # ---- 应用 ----
    app_name: str = Field(default="Admin", description="应用显示名称")
    app_env: Literal["development", "staging", "production"] = Field(
        default="development",
        description="运行环境：开发 / 预发 / 生产",
    )
    app_debug: bool = Field(default=False, description="调试模式开关；生产必须 false")
    app_host: str = Field(default="127.0.0.1", description="应用监听地址")
    app_port: int = Field(default=8030, ge=1, le=65535, description="应用监听端口")
    app_secret_key: SecretStr = Field(
        description="JWT 签发与 CSRF 密钥；生产必须 ≥ 32 字节随机值",
    )

    # ---- PostgreSQL ----
    postgres_host: str = Field(default="127.0.0.1", description="Postgres 主机")
    postgres_port: int = Field(default=5432, ge=1, le=65535, description="Postgres 端口")
    postgres_db: str = Field(description="Postgres 数据库名")
    postgres_user: str = Field(description="Postgres 用户名")
    postgres_password: SecretStr = Field(description="Postgres 密码")
    postgres_echo: bool = Field(default=False, description="是否回显 SQL 语句（调试用）")

    # ---- Redis ----
    redis_host: str = Field(default="127.0.0.1", description="Redis 主机")
    redis_port: int = Field(default=6379, ge=1, le=65535, description="Redis 端口")
    redis_password: SecretStr = Field(
        default=SecretStr(""),
        description="Redis 密码；空串表示无密码",
    )
    redis_db: int = Field(default=0, ge=0, le=15, description="Redis 逻辑库索引")

    # ---- 文件上传 ----
    upload_dir: str = Field(
        default="uploads",
        description="上传根目录；相对项目根或绝对路径；生产建议挂独立卷",
    )
    upload_max_mb: int = Field(
        default=5,
        ge=1,
        le=100,
        description="单文件最大 MB；超出拒收",
    )
    upload_url_prefix: str = Field(
        default="/uploads",
        description="上传文件对外 URL 前缀；与 StaticFiles mount 对齐",
    )
    upload_backend: Literal["local", "s3"] = Field(
        default="local",
        description="上传后端：local=本地 StaticFiles；s3=S3/MinIO/R2/OSS 任意兼容实现",
    )

    # ---- S3 兼容对象存储（upload_backend=s3 时必填） ----
    s3_endpoint_url: str = Field(
        default="",
        description="自定义 endpoint；AWS S3 留空，MinIO/R2/OSS 填对应地址",
    )
    s3_region: str = Field(default="us-east-1", description="区域；MinIO 随便填")
    s3_bucket: str = Field(default="", description="桶名")
    s3_access_key: str = Field(default="", description="Access Key ID")
    s3_secret_key: SecretStr = Field(default=SecretStr(""), description="Secret Access Key")
    s3_public_url_base: str = Field(
        default="",
        description=("对象公开 URL 前缀（如 CDN / 公开桶根）；留空则返回 presigned GET URL"),
    )

    # ---- 可观测性 ----
    sentry_dsn: SecretStr = Field(
        default=SecretStr(""),
        description="Sentry DSN；空串表示不启用。未配置时 Sentry SDK 空转",
    )
    sentry_traces_sample_rate: float = Field(
        default=0.1,
        ge=0.0,
        le=1.0,
        description="Sentry 性能采样率；生产可调低以控量",
    )
    otel_exporter_otlp_endpoint: str = Field(
        default="",
        description=(
            "OTLP gRPC 接收端点（如 tempo:4317 / jaeger:4317）；"
            "空串 = 不启用 OpenTelemetry traces（dev 默认）"
        ),
    )

    # ---- JWT ----
    jwt_algorithm: str = Field(
        default="HS256",
        description="JWT 签名算法；默认对称签名 HS256，够用且与 app_secret_key 配套",
    )
    access_token_expire_minutes: int = Field(
        default=15,
        ge=1,
        description="Access Token 过期分钟数；默认 15 分钟，短期内失效降低泄露影响",
    )
    refresh_token_expire_days: int = Field(
        default=7,
        ge=1,
        description="Refresh Token 过期天数；默认 7 天，用于静默续签 access token",
    )

    # ---- 邮件 ----
    mail_backend: Literal["console", "smtp", "noop"] = Field(
        default="console",
        description=(
            "邮件后端：console 打印到 stdout（dev 默认）/ smtp 真投递 / noop 吞掉（测试）"
        ),
    )
    mail_smtp_host: str = Field(default="", description="SMTP 主机；mail_backend=smtp 时必填")
    mail_smtp_port: int = Field(default=465, ge=1, le=65535, description="SMTP 端口")
    mail_smtp_user: str = Field(default="", description="SMTP 用户名；空表示无需鉴权")
    mail_smtp_password: SecretStr = Field(
        default=SecretStr(""),
        description="SMTP 密码 / 授权码；空表示无需鉴权",
    )
    mail_smtp_use_ssl: bool = Field(
        default=True,
        description="是否使用 SSL（465）；STARTTLS (587) 请设为 False 并扩展 aiosmtplib 参数",
    )
    mail_from: str = Field(
        default="no-reply@example.com",
        description="发件人地址；应是实际邮箱或配 SPF 的域名",
    )
    mail_from_name: str = Field(
        default="Admin 系统",
        description="发件人显示名；收件人看到的 From 后缀",
    )

    # ---- 站点 URL ----
    site_url: str = Field(
        default="http://localhost:8030",
        description="对外可访问的站点 URL；邮件里的链接会基于这个拼",
    )

    # ---- 系统事件通知（发 TG / WA / Webhook 用）----
    system_notify_channels: str = Field(
        default="",
        description=(
            "系统告警走的通道 code 列表，逗号分隔；如 'ops_telegram,alerts_webhook'。"
            "空串 = 不发送。用于登录/注册/管理员敏感操作事件。"
        ),
    )

    # ---- OAuth（各家 provider 的 client_id / secret） ----
    oauth_github_client_id: str = Field(default="", description="GitHub OAuth App Client ID")
    oauth_github_client_secret: SecretStr = Field(
        default=SecretStr(""),
        description="GitHub OAuth App Client Secret",
    )
    oauth_wechat_app_id: str = Field(default="", description="微信开放平台网站应用 AppID")
    oauth_wechat_app_secret: SecretStr = Field(
        default=SecretStr(""),
        description="微信开放平台网站应用 AppSecret",
    )

    @property
    def postgres_async_dsn(self) -> str:
        """asyncpg 连接串，供 SQLAlchemy AsyncEngine 与 Alembic 使用。

        注意：**故意用普通 `@property` 而非 `@computed_field`**，
        避免 DSN 含明文密码被 Pydantic 序列化进 model_dump / repr 导致日志泄露。
        """
        password = self.postgres_password.get_secret_value()
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        """Redis 连接 URL（含可选密码）。同样不做 computed_field 以避免密码泄露。"""
        password = self.redis_password.get_secret_value()
        auth = f":{password}@" if password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @property
    def is_production(self) -> bool:
        """是否生产环境；用于区分日志格式、错误页展示细节等。"""
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    """获取配置单例。使用 lru_cache 避免重复读取 .env。"""
    return Settings()
