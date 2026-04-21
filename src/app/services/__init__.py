"""业务编排层。

职责：
- 组合 repository + 外部依赖（邮件、短信、Casbin）实现用户故事；
- 所有与 DB 的交互通过传入的 AsyncSession，不自行管理事务（由 API/Portal 层控制）；
- 抛业务异常（领域级），API 层捕获并映射为 HTTP 状态码。
"""
