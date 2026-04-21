"""Taskiq broker 工厂：按环境挑选实现。

- 测试（`APP_ENV=testing` 或 `pytest` 检测）→ InMemoryBroker，enqueue 即执行；
- 其他环境 → ListQueueBroker(Redis)。

暴露单例 `broker`，任务代码 `@broker.task` 装饰，路由代码
`await task.kiq(...)` 入队。
"""

from __future__ import annotations

import sys

from taskiq import AsyncBroker, InMemoryBroker
from taskiq_redis import ListQueueBroker, RedisAsyncResultBackend

from app.core.config import get_settings


def _build_broker() -> AsyncBroker:
    settings = get_settings()
    # 测试环境（pytest 加载时检测 sys.modules）→ 进程内 broker，enqueue = 同步执行
    if "pytest" in sys.modules:
        return InMemoryBroker()

    url = settings.redis_url
    return ListQueueBroker(url=url, queue_name="default").with_result_backend(
        RedisAsyncResultBackend(redis_url=url, result_ex_time=3600),
    )


broker: AsyncBroker = _build_broker()
