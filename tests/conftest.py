"""pytest 根配置。

约定：
- `client` fixture：httpx 异步客户端，直连 ASGI（不走网络）；
- `db_session` fixture：AsyncSession；结束时把所有 RBAC 相关业务表清空，
  保证测试间数据隔离。选择 TRUNCATE 而非事务回滚，是因为 Casbin 适配器
  用独立连接，需要测试里显式 commit 才能让它看到数据——这与事务内回滚冲突。
"""

import contextlib
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import text

from app.core.db import dispose_engine, get_session_factory
from app.core.redis import get_redis
from app.main import create_app

# 测试间需要清空的业务表（顺序重要：先关联表，再主表，避免 FK 报错）
_TEST_CLEANUP_TABLES: tuple[str, ...] = (
    "user_roles",
    "role_menus",
    "casbin_rule",
    "menus",
    "roles",
    "member_oauth_identities",  # FK → members，要在 members 之前删
    "members",  # member.level_id FK → member_levels，要在 member_levels 之前删
    "member_levels",
    "levels",
    "positions",
    "depts",
    "dict_items",
    "dict_types",
    "configs",
    "feature_flags",
    "notification_channels",
    "notices",
    "audit_logs",  # actor_user_id FK → users，要在 users 之前删
    "password_reset_tokens",  # 无 FK，放 users 之前更干净
    "users",  # 最后删，因为其他表可能 FK 指向 users
)


class _CSRFAwareClient(AsyncClient):
    """测试用：在所有 unsafe 请求上自动附带 X-CSRF-Token 头。

    测试业务代码无需感知 CSRF —— 但 middleware 必须真正运行（不能豁免），
    否则就失去了防护测试价值。折中：Cookie 走 jar 自动携带，header 由此处自动补。
    """

    async def request(self, method: str, url, *args, **kwargs):  # type: ignore[override, no-untyped-def]
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            token = self.cookies.get("csrftoken")
            if token:
                headers = dict(kwargs.get("headers") or {})
                if not any(k.lower() == "x-csrf-token" for k in headers):
                    headers["X-CSRF-Token"] = token
                    kwargs["headers"] = headers
        return await super().request(method, url, *args, **kwargs)


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """httpx 异步客户端，直连 ASGI app（不走网络）。

    首个 GET / 会让 CSRF middleware 下发 csrftoken cookie；后续 unsafe 请求
    由 _CSRFAwareClient 自动回传 header，达成 double-submit 校验。
    """
    app = create_app()
    transport = ASGITransport(app=app)
    async with _CSRFAwareClient(transport=transport, base_url="http://test") as ac:
        # 预取 CSRF cookie；路径任意非豁免路径均可，/ 最便宜
        await ac.get("/")
        yield ac


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """DB 测试 session：结束时清空业务表，保证测试隔离。

    前置条件：`alembic upgrade head` 已把 schema 建好。

    不在 fixture 里 dispose_engine —— 那会在每个 test function 的 loop 结束时
    试图关闭 asyncpg 连接，触发 "Event loop is closed"。engine 由 session 级
    fixture 统一清理。
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        finally:
            await session.rollback()
            existing_rows = await session.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                ),
            )
            existing = {row[0] for row in existing_rows}
            for table in _TEST_CLEANUP_TABLES:
                if table in existing:
                    await session.execute(text(f"DELETE FROM {table}"))
            await session.commit()


@pytest.fixture(scope="session", autouse=True)
async def _cleanup_engine_at_session_end() -> AsyncIterator[None]:
    """整个测试 session 结束时释放引擎。"""
    yield
    await dispose_engine()


@pytest.fixture(autouse=True)
async def _flush_redis_between_tests() -> AsyncIterator[None]:
    """清空 Redis 限流计数器，避免跨用例累积 → 误触发 429。"""
    with contextlib.suppress(Exception):
        await get_redis().flushdb()
    yield
