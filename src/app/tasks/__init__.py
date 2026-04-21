"""Taskiq 异步任务入口：broker 初始化 + 全部任务注册。

设计：
- 一条 Redis ListQueueBroker 作为 MQ；同一 Redis 既存 rate-limit 计数也当队列
  没问题（用的是不同的键前缀 / LIST 数据结构）；要拆出独立 Redis 再改 URL；
- `InMemoryBroker` 是 Taskiq 内置的进程内假 broker：测试 / dev 无 worker 时
  enqueue = 直接 await 任务函数，避免 "消息丢失" 错觉；
- worker 启动命令：`taskiq worker app.tasks:broker`

任务编写约定：
- 尽量无状态 / 幂等；失败要么重试要么记审计
- 长耗时（> 10s）任务要打进度日志
- 不要在任务里做数据库写 + 发邮件混用 —— 各自 commit 各自的事务
"""

from app.tasks.broker import broker
from app.tasks.cleanup import cleanup_expired_reset_tokens, cleanup_old_audit_logs
from app.tasks.email import send_email
from app.tasks.notify import send_notification
from app.tasks.scheduler import scheduler

# 注意：所有 @broker.task 装饰的函数必须在 broker 初始化后导入一次，
# 否则 worker 进程扫不到。此处的 import 就是注册动作。
__all__ = [
    "broker",
    "cleanup_expired_reset_tokens",
    "cleanup_old_audit_logs",
    "scheduler",
    "send_email",
    "send_notification",
]
