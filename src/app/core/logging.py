"""structlog 配置。

硬性约定：
- 禁用 `print`，业务代码一律通过 `structlog.get_logger(__name__)` 输出；
- 开发环境用彩色控制台渲染，生产用 JSON 便于采集。

调用时机：应用启动（`lifespan` 里）调用 `configure_logging()` 一次即可。
"""

import logging
import sys
from typing import Any

import structlog

from app.core.config import get_settings


def configure_logging() -> None:
    """配置 structlog + 标准库 logging 转发。

    - 合并 contextvars（便于注入 request_id / trace_id）；
    - 开发环境彩色输出，其他环境 JSON 输出；
    - 同时接管 Python 标准库 `logging`，第三方库（uvicorn / SQLAlchemy）日志也走同一格式。
    """
    settings = get_settings()

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: Any = (
        structlog.dev.ConsoleRenderer(colors=True)
        if not settings.is_production
        else structlog.processors.JSONRenderer()
    )

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.DEBUG if settings.app_debug else logging.INFO,
        ),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    # 让标准库 logging 也走 structlog 渲染（uvicorn/sqlalchemy 等）
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared_processors,
            processor=renderer,
        ),
    )
    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(logging.DEBUG if settings.app_debug else logging.INFO)
