"""Casbin AsyncEnforcer 单例 + 跨进程策略同步。

- 使用 `casbin_async_sqlalchemy_adapter.Adapter`，policy 落 `casbin_rule` 表；
- 启动时 load_policy 一次，之后 enforce 纯内存；
- 业务层修改权限数据（user_roles / role_menus）后调 `rebuild_policies_from_db`
  重建快照 + 广播 Redis pub/sub 消息；
- 多实例 / 多进程部署时，每个进程启动一个 `run_reload_watcher` 协程监听
  `casbin:reload` 频道，收到消息即 `load_policy()` 重新从 DB 拉全量。
  避免了"改了 DB 但其他进程不知道"的常见坑。
"""

import asyncio
import contextlib
from dataclasses import dataclass
from pathlib import Path

import structlog
from casbin import AsyncEnforcer
from casbin_async_sqlalchemy_adapter import Adapter

from app.core.config import get_settings
from app.core.redis import get_redis

_MODEL_CONF_PATH = Path(__file__).parent / "model.conf"

# Redis pub/sub 频道：任何写 casbin_rule 的进程广播此消息，订阅方重载。
RELOAD_CHANNEL = "casbin:reload"

logger = structlog.get_logger(__name__)


@dataclass
class _EnforcerState:
    """Casbin enforcer 单例状态容器。"""

    enforcer: AsyncEnforcer | None = None


_state = _EnforcerState()


async def get_enforcer() -> AsyncEnforcer:
    """懒加载 AsyncEnforcer；首次调用时建表 + 加载 policy。

    注意：`Adapter` 内部自行创建 engine 与 casbin_rule 表，
    schema 不走我们的 Alembic。这是换取"adapter 自管"简单性的折衷。
    """
    if _state.enforcer is None:
        settings = get_settings()
        adapter = Adapter(settings.postgres_async_dsn)
        await adapter.create_table()
        enforcer = AsyncEnforcer(str(_MODEL_CONF_PATH), adapter)
        await enforcer.load_policy()
        _state.enforcer = enforcer
    return _state.enforcer


async def dispose_enforcer() -> None:
    """释放 enforcer 单例；供应用关闭与测试 fixture 使用。"""
    _state.enforcer = None


async def publish_reload() -> None:
    """发布一条"请求全量重载"的消息；失败静默（Redis 挂了也不能拒权限写入）。"""
    redis = get_redis()
    with contextlib.suppress(Exception):
        await redis.publish(RELOAD_CHANNEL, "1")


async def run_reload_watcher() -> None:
    """常驻协程：订阅 casbin:reload，收到通知即 load_policy()。

    由 main.py 的 lifespan 拉起；应用关闭时取消即可。
    Redis 连接异常会被日志记下并重试（指数退避），不会让 watcher 彻底退出。
    """
    backoff = 1
    while True:
        try:
            redis = get_redis()
            pubsub = redis.pubsub()
            await pubsub.subscribe(RELOAD_CHANNEL)
            logger.info("casbin.watcher.subscribed", channel=RELOAD_CHANNEL)
            backoff = 1  # 连上就重置退避
            async for msg in pubsub.listen():
                if msg.get("type") != "message":
                    continue
                enforcer = await get_enforcer()
                await enforcer.load_policy()
                logger.info(
                    "casbin.policies_reloaded",
                    policies=len(enforcer.get_policy()),
                    grouping=len(enforcer.get_grouping_policy()),
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("casbin.watcher.error", err=str(exc), retry_in=backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)
