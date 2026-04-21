"""Taskiq Scheduler：按 cron 触发已注册任务。

设计：
- **LabelScheduleSource** 扫描所有带 `schedule` label 的任务，支持 cron 表达式；
- 配合独立进程 `taskiq scheduler app.tasks:scheduler` 运行；
- 触发后仍然走 broker（走 Redis 队列），由 worker 真正执行；
- `InMemoryBroker`（测试）下 scheduler 本身也是可构造的，只是没人会去启动它。

启动命令：
    # 生产：独立 scheduler 进程（只负责发布调度，执行靠 worker）
    taskiq scheduler app.tasks:scheduler
    # 同步起 worker：
    taskiq worker app.tasks:broker --workers 2

如需更动态（从 DB 读调度）：换 LabelScheduleSource → RedisScheduleSource / 自定 DB source。
"""

from __future__ import annotations

from taskiq import TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource

from app.tasks.broker import broker

# 同一个 broker 扫描其 task registry，找出所有带 schedule label 的任务
scheduler = TaskiqScheduler(
    broker=broker,
    sources=[LabelScheduleSource(broker)],
)
