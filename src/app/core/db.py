"""数据库连接层：AsyncEngine 与 AsyncSession 工厂。

设计：
- 引擎进程级单例，复用连接池；
- `get_session` 作为 FastAPI 依赖，每请求一个独立 session，自动关闭；
- `pool_pre_ping=True` 让空闲连接被 PG 断开后自动重连，避免 stale connection；
- 单例状态封装在 `_DatabaseState` 实例里，避免 `global` 语句污染代码风格。
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings


@dataclass
class _DatabaseState:
    """进程级数据库状态容器；封装起来避免裸 global。"""

    engine: AsyncEngine | None = None
    session_factory: async_sessionmaker[AsyncSession] | None = None


_state = _DatabaseState()


def get_engine() -> AsyncEngine:
    """懒加载 AsyncEngine；测试可通过 `dispose_engine()` 释放并重建。"""
    if _state.engine is None:
        settings = get_settings()
        _state.engine = create_async_engine(
            settings.postgres_async_dsn,
            echo=settings.postgres_echo,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
        )
    return _state.engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """懒加载 session 工厂，绑定到当前 engine。"""
    if _state.session_factory is None:
        _state.session_factory = async_sessionmaker(
            get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _state.session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：yield 一个 AsyncSession，离开 context 自动关闭。

    业务层通常无需直接调用 `commit`；这里不隐式提交，避免吞掉应用层错误。
    """
    session_factory = get_session_factory()
    async with session_factory() as session:
        yield session


async def dispose_engine() -> None:
    """关闭引擎并清空状态；供应用关闭钩子与测试 fixture 使用。"""
    if _state.engine is not None:
        await _state.engine.dispose()
    _state.engine = None
    _state.session_factory = None
