"""Admin 后台应用包。

重构自 FastAPI+LayUI v2.8.0，采用 FastAPI 最新稳定版 + SQLModel + HTMX/Alpine SSR。
目录约定：
    core/           基础设施（配置、数据库、缓存、日志、可观测性）
    domain/         纯业务模型（无框架依赖）
    models/         SQLModel 表定义
    schemas/        Pydantic 入参/出参
    repositories/   数据访问层
    services/       业务编排
    api/v1/         JSON API
    portals/        多前台 SSR 视图（admin / client / mobile 可扩展）
    middleware/     中间件（鉴权 / CSRF / 限流 / Request ID）
    rbac/           Casbin 策略
    tasks/          Taskiq 异步任务
"""
