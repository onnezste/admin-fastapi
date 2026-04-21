"""数据访问层：封装 ORM 查询，隔离 service 层与 SQLAlchemy 细节。

约定：
- 只负责查询/存取，不做业务判断（业务规则放 service）；
- 所有方法接 AsyncSession 参数，不自管连接；
- 软删：所有"列表/按 id 查单条"的查询默认过滤 deleted_at IS NULL，
  要查含已删的用特殊方法名（include_deleted=True 参数）。
"""
