"""数据库连接集成测试。

前置条件：docker compose up -d postgres 已启动。
验证：engine + session 工厂 + get_session 依赖能对真实 PG 执行 SELECT 1。
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import dispose_engine, get_engine, get_session, get_session_factory


@pytest.fixture(autouse=True)
async def _reset_engine_between_tests() -> None:
    """每个用例前后释放引擎，防止连接池状态跨测试污染。"""
    await dispose_engine()
    yield
    await dispose_engine()


async def test_engine_can_execute_select_one() -> None:
    """AsyncEngine 能连通 PG 并返回 1。"""
    engine = get_engine()
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT 1"))
        assert result.scalar_one() == 1


async def test_session_factory_yields_working_session() -> None:
    """async_sessionmaker 产出的 AsyncSession 能跑简单查询。"""
    factory = get_session_factory()
    async with factory() as session:
        assert isinstance(session, AsyncSession)
        result = await session.execute(text("SELECT 2"))
        assert result.scalar_one() == 2


async def test_get_session_dependency_yields_and_closes() -> None:
    """FastAPI 依赖函数：从生成器取 session、执行查询、退出时 context manager 正常闭合。"""
    agen = get_session()
    session = await anext(agen)

    result = await session.execute(text("SELECT 3"))
    assert result.scalar_one() == 3

    # 生成器退出应正常结束（async with 内部闭合 session）
    with pytest.raises(StopAsyncIteration):
        await anext(agen)
