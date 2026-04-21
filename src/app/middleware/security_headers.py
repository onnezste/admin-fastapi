"""安全响应头 middleware：一刀切给所有响应附加最佳实践安全头。

为什么自建而不用第三方：
- secure / starlette-security 都偏配置复杂；
- 本项目头部需求固定且少量，自己写 30 行更透明；
- 可以按环境动态调整（dev 下不加 HSTS 避免 localhost 被强制 HTTPS）。

附加的头：
- X-Content-Type-Options: nosniff         —— 禁 MIME 嗅探
- X-Frame-Options: DENY                   —— 防 clickjacking（iframe 嵌入）
- Referrer-Policy: strict-origin-when-cross-origin —— 最小泄漏 Referer
- Permissions-Policy: 关掉 camera/mic/geo —— 默认最小权限
- Strict-Transport-Security（仅生产）       —— 强制 HTTPS
- Content-Security-Policy                 —— 脚本 / 样式白名单；仅同源 + inline
  （inline 是为了兼容 HTMX / Alpine 的内联事件处理）
"""

from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import get_settings


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """把安全头一次性加到所有响应上。

    HTML 页面和 API 响应共享同一套头（足够通用）；有特殊需求的路由
    可以在 handler 里覆盖 response.headers 中的字段。
    """

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        settings = get_settings()

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=()",
        )

        # CSP：允许同源 + 内联脚本 / 样式（HTMX hx-* 属性、Alpine x-data 都是内联）。
        # `'unsafe-eval'` 是 Alpine.js 标准构建的刚需——它通过 `new Function(expr)` 解析
        #   `x-data` / `x-init` / `x-show` 等表达式；没有这条 CSP，Alpine 全站失效（toast
        #   不消失、按钮不响应、下拉不工作）。如需强化，可以换 Alpine 的 `csp` 构建并移除它。
        # 严格禁内联需额外给每段内联脚本打 nonce，复杂度陡增；本模板选"同源 + inline + eval"
        # 这一折中，由业务团队按需加严。
        response.headers.setdefault(
            "Content-Security-Policy",
            (
                "default-src 'self'; "
                "img-src 'self' data: https:; "
                "style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
                "font-src 'self' data:; "
                "connect-src 'self'; "
                "frame-ancestors 'none';"
            ),
        )

        if settings.is_production:
            # HSTS：仅生产开启，避免 dev/localhost 被浏览器记住强制 HTTPS
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )

        return response
