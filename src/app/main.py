"""FastAPI 应用工厂与入口。

约定：
- `create_app()` 负责装配，供测试与生产统一入口；
- 严禁在此文件引入业务逻辑，仅做装配与生命周期管理；
- Sentry 必须在 FastAPI 实例化之前 init，否则启动期异常捕获不到。
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.v1 import v1_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.telemetry import setup_prometheus, setup_sentry, setup_tracing
from app.middleware.access_log import AccessLogMiddleware
from app.middleware.csrf import CSRFMiddleware
from app.middleware.errors import register_error_handlers
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.portals.admin import admin_router
from app.portals.admin.deps import _RedirectToLogin as _AdminRedirectToLogin
from app.portals.admin.deps import redirect_to_login_handler as admin_redirect_to_login_handler
from app.portals.client import client_router
from app.portals.client.deps import _RedirectToLogin as _ClientRedirectToLogin
from app.portals.client.deps import redirect_to_login_handler as client_redirect_to_login_handler
from app.rbac.enforcer import get_enforcer, run_reload_watcher

logger = structlog.get_logger(__name__)

# 项目根目录（用于 StaticFiles 定位）
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """应用生命周期钩子：启动初始化，关闭时清理资源。

    启动时：
    - 触发 Casbin 单例初始化（load_policy 从 DB 灌内存）
    - 拉起 run_reload_watcher 协程，订阅 Redis 以便策略变化时热重载
    关闭时：
    - 取消 watcher 协程
    """
    configure_logging()
    settings = get_settings()
    logger.info(
        "app.startup",
        name=settings.app_name,
        env=settings.app_env,
        debug=settings.app_debug,
    )

    # 预热 Casbin 单例 + 拉起策略重载 watcher
    await get_enforcer()
    watcher_task = asyncio.create_task(run_reload_watcher(), name="casbin-reload-watcher")

    try:
        yield
    finally:
        watcher_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher_task
        logger.info("app.shutdown")


def create_app() -> FastAPI:
    """创建并配置 FastAPI 应用实例。"""
    # Sentry 在 FastAPI 构造前 init，才能捕获启动期错误
    setup_sentry()

    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        description="FastAPI + HTMX + Alpine 现代化管理后台",
        version="3.0.0",
        debug=settings.app_debug,
        lifespan=lifespan,
    )

    # 中间件执行顺序：最后 add 的最外层。access log 在最外，CSRF / security 在内。
    # 请求方向：AccessLog → SecurityHeaders → CSRF → route
    # 响应方向：route → CSRF → SecurityHeaders → AccessLog
    app.add_middleware(CSRFMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(AccessLogMiddleware)

    # Prometheus /metrics：默认排除 /health / /metrics / /docs 不染指标
    setup_prometheus(app)
    # OpenTelemetry：未配 OTEL_EXPORTER_OTLP_ENDPOINT 时空转
    setup_tracing(app)

    # 静态资源
    app.mount(
        "/static",
        StaticFiles(directory=str(_PROJECT_ROOT / "static")),
        name="static",
    )

    # 用户上传文件：按 settings.upload_dir 挂对外 URL 前缀；
    # 目录不存在时自动创建，避免首次部署启动失败
    upload_dir_path = Path(settings.upload_dir)
    if not upload_dir_path.is_absolute():
        upload_dir_path = _PROJECT_ROOT / upload_dir_path
    upload_dir_path.mkdir(parents=True, exist_ok=True)
    app.mount(
        settings.upload_url_prefix,
        StaticFiles(directory=str(upload_dir_path)),
        name="uploads",
    )

    # 把 portal 的未登录重定向异常映射为 302（admin + client 两组独立）
    app.add_exception_handler(_AdminRedirectToLogin, admin_redirect_to_login_handler)  # type: ignore[arg-type]
    app.add_exception_handler(_ClientRedirectToLogin, client_redirect_to_login_handler)  # type: ignore[arg-type]

    # 403 / 404 友好错误页（按路径分发 JSON 或 HTML）
    register_error_handlers(app)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        """存活探针：返回固定 ok 字符串，供 K8s / LB 健康检查使用。"""
        return {"status": "ok"}

    # JSON API v1
    app.include_router(v1_router)

    # SSR portal：admin 后台
    app.include_router(admin_router)

    # SSR portal：C 端门户（占根路径；必须最后挂以免吞掉 /admin / /api）
    app.include_router(client_router)

    return app


app = create_app()
