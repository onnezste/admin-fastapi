"""可观测性接入：Sentry + Prometheus + OpenTelemetry traces。

调用约定：
- `setup_sentry()` 在 main.py create_app() 前调用一次；DSN 空串则空转；
- `setup_prometheus(app)` 装 instrumentator + 暴露 /metrics 端点，
  返回的 `Instrumentator` 对象的 `expose()` 必须在 lifespan 启动后调用，
  否则指标路由不会注册——这里封装成 `on_startup` hook；
- `setup_tracing(app)` 装 OpenTelemetry FastAPI / SQLAlchemy / Redis 三套
  自动插桩；未配 `OTEL_EXPORTER_OTLP_ENDPOINT` 时空转（本地 dev 不需要）。
"""

import sentry_sdk
import structlog
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_fastapi_instrumentator import Instrumentator
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


def setup_sentry() -> bool:
    """未配置 DSN 时什么都不做，返回 False；配置了则初始化，返回 True。"""
    settings = get_settings()
    dsn = settings.sentry_dsn.get_secret_value().strip()
    if not dsn:
        return False

    sentry_sdk.init(
        dsn=dsn,
        environment=settings.app_env,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        integrations=[
            StarletteIntegration(),
            FastApiIntegration(),
            SqlalchemyIntegration(),
        ],
        # 避免用户密码 / token 被上报；默认已对敏感字段做打码，但这里显式关闭 PII
        send_default_pii=False,
    )
    return True


def setup_tracing(app: FastAPI) -> bool:
    """启用 OpenTelemetry traces。

    未配置 `OTEL_EXPORTER_OTLP_ENDPOINT` 环境变量时空转返回 False，
    避免本地开发强依赖 OTel collector。
    """
    settings = get_settings()
    endpoint = settings.otel_exporter_otlp_endpoint.strip()
    if not endpoint:
        return False

    resource = Resource.create(
        {
            "service.name": settings.app_name,
            "service.namespace": "admin",
            "deployment.environment": settings.app_env,
            "service.version": "3.0.0",
        },
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)),
    )
    trace.set_tracer_provider(provider)

    # 三套自动插桩：HTTP / DB / Redis
    FastAPIInstrumentor.instrument_app(app, excluded_urls="/health,/metrics")
    SQLAlchemyInstrumentor().instrument()
    RedisInstrumentor().instrument()

    logger.info("otel.tracing.enabled", endpoint=endpoint, service=settings.app_name)
    return True


def setup_prometheus(app: FastAPI) -> Instrumentator:
    """挂 Prometheus instrumentator 并暴露 /metrics。

    覆盖的默认指标：http_requests_total / http_request_duration_seconds /
    http_request_size_bytes 等 RED + 大小分布；默认排除 /metrics /health /docs。
    """
    instrumentator = Instrumentator(
        should_group_status_codes=True,
        should_ignore_untemplated=True,
        excluded_handlers=["/health", "/metrics", "/docs", "/openapi.json", "/redoc"],
    )
    instrumentator.instrument(app)
    instrumentator.expose(app, endpoint="/metrics", include_in_schema=False)
    return instrumentator
