"""JSON API 层。

面向第三方 / 移动端 / SPA 的 REST 接口。
与 `portals/` 下的 SSR 视图共用 `services/` 业务层，但走不同的依赖注入策略：
API 层返回 401/403 JSON，portals 层走重定向。
"""
