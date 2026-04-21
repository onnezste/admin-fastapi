"""多前台容器。

每个子包代表一个独立 SSR 前台（admin / client / mobile ...），对外导出
`xxx_router: APIRouter`，由 `main.py` 统一挂载到不同前缀。

共用业务层（services / repositories / models）一套，portal 只关心呈现与交互。
"""
