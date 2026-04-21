"""Alembic 迁移入口。

差异化设计：
- 不在 alembic.ini 里硬编码 sqlalchemy.url，改由 `app.core.config.Settings` 注入，
  保证 dev/staging/prod 统一走环境变量；
- target_metadata 取自 SQLModel.metadata，所有 ORM 模型在此处 import 一次即可被
  autogenerate 发现；
- 使用 async 引擎 + NullPool（迁移期间一次性连接，不需要连接池复用）。
"""

import asyncio
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# 使 src/ 布局下的 `app` 包可被导入（alembic 从项目根目录执行）
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from app.core.config import get_settings  # noqa: E402  - 必须在 sys.path 调整之后

# alembic 配置对象
config = context.config

# 标准库 logging 配置
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 从 Settings 注入 DSN，覆盖 alembic.ini 中的占位值
config.set_main_option("sqlalchemy.url", get_settings().postgres_async_dsn)

# ---- 模型 metadata ----
# 仅 import `app.models` 包，其 __init__.py 会递归加载所有表模型到 metadata。
# 新增模型时只需在 `app/models/__init__.py` 里追加一行 import。
from sqlmodel import SQLModel  # noqa: E402

import app.models  # noqa: E402, F401

target_metadata = SQLModel.metadata


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL，不连接数据库。

    适用于把迁移 SQL 交给 DBA 人工执行的场景。
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


# Casbin 适配器自建的表不归 SQLModel 管，不参与 autogenerate diff
_CASBIN_TABLES = frozenset({"casbin_rule"})


def _include_object(
    obj: object,
    name: str | None,
    type_: str,
    _reflected: bool,
    _compare_to: object,
) -> bool:
    """过滤器：排除 Casbin 自建表，防止 autogenerate 产生 drop_table/create_table 噪声。"""
    return not (type_ == "table" and name in _CASBIN_TABLES)


def do_run_migrations(connection: Connection) -> None:
    """同步回调：在 async 连接上运行迁移逻辑。"""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=_include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """在线模式：建立 async 连接后委托到 do_run_migrations。"""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """在线模式入口：驱动事件循环跑异步迁移。"""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
