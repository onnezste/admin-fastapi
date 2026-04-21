"""访问日志中间件：每请求 request_id + 结构化 access 日志。

行为：
- 进入时生成（或沿用上游传入的） X-Request-ID；绑进 structlog contextvars；
- 响应时：记一条 access 日志含 method/path/status/duration_ms，
  以及响应头 X-Request-ID 回显给客户端便于排错。
"""

import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

logger = structlog.get_logger(__name__)

_REQUEST_ID_HEADER = "X-Request-ID"


class AccessLogMiddleware(BaseHTTPMiddleware):
    """包一层 HTTP middleware 发放 request_id + 输出 access log。"""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get(_REQUEST_ID_HEADER) or uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers[_REQUEST_ID_HEADER] = request_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            # 静态文件 & 健康检查不打 access 日志，减少噪声
            if not request.url.path.startswith(("/static", "/health", "/metrics")):
                logger.info(
                    "access",
                    method=request.method,
                    path=request.url.path,
                    status=status_code,
                    duration_ms=duration_ms,
                    client=request.client.host if request.client else None,
                )
