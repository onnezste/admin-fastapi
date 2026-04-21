# Runbook / 操作手册

线上应急 + 日常维护操作指南。**每条都先在 staging 演练过再到生产跑**。

目录：

- [账号相关](#账号相关)
  - [重置超管密码](#重置超管密码)
  - [应急冻结账号](#应急冻结账号)
  - [强制登出某用户（吊销其所有 token）](#强制登出某用户吊销其所有-token)
  - [解锁被锁定账号](#解锁被锁定账号)
- [RBAC / 权限](#rbac--权限)
  - [把超管权限临时授给某用户](#把超管权限临时授给某用户)
  - [排查"有角色但进不去某菜单"](#排查有角色但进不去某菜单)
  - [手动重建 Casbin 策略](#手动重建-casbin-策略)
- [缓存 / Redis](#缓存--redis)
  - [清 Feature Flag 缓存](#清-feature-flag-缓存)
  - [清通知通道缓存](#清通知通道缓存)
  - [一键全清 Redis](#一键全清-redis)
- [数据库](#数据库)
  - [备份 / 恢复](#备份--恢复)
  - [回滚到上一版迁移](#回滚到上一版迁移)
  - [查询慢 SQL](#查询慢-sql)
- [通知 / 邮件](#通知--邮件)
  - [切换邮件后端（SMTP ↔ Resend）](#切换邮件后端smtp--resend)
  - [测试通道配置](#测试通道配置)
  - [按类型整体关停（合规场景）](#按类型整体关停合规场景)
- [日志 / 可观测](#日志--可观测)
  - [按 request_id 查完整调用链](#按-request_id-查完整调用链)
  - [查某用户的所有审计轨迹](#查某用户的所有审计轨迹)
- [异步任务 / 定时任务](#异步任务--定时任务)
  - [Worker 没消费任务](#worker-没消费任务)
  - [Scheduler 没触发 cron](#scheduler-没触发-cron)
  - [手动入队一个任务](#手动入队一个任务)
  - [查看失败任务](#查看失败任务)
- [站内信 / SSE](#站内信--sse)
  - [SSE 连接建立后立即断开](#sse-连接建立后立即断开)
  - [Nginx 反代下 SSE 不工作](#nginx-反代下-sse-不工作)
  - [手动给某会员发站内信](#手动给某会员发站内信)
- [上线 / 部署](#上线--部署)
  - [一键部署](#一键部署)
  - [紧急回滚到上一版](#紧急回滚到上一版)
  - [滚动重启不丢请求](#滚动重启不丢请求)
  - [部署失败该怎么办](#部署失败该怎么办)

---

## 账号相关

### 重置超管密码

忘了 `admin` 密码、或超管账号被人改走：

**方法 1：走 forgot-password 流程**（推荐，要邮箱通）

```bash
# 在 DB 里查 admin 的邮箱
docker exec admin_postgres psql -U admin -d admin -c \
  "SELECT id, username, email FROM users WHERE username='admin';"

# 如果有邮箱 → 访问 /admin/forgot-password 输入邮箱即可
# （邮件走 MAIL_BACKEND=console 时 docker logs admin_app 能看到链接）
```

**方法 2：直接改 DB 密码哈希**（邮箱不通，或紧急）

```bash
# 生成新密码哈希（一次性）
docker exec admin_app python -c "
from app.core.security import hash_password
print(hash_password('NewPass2026!'))
"
# 输出类似 $argon2id$v=19$m=65536,t=3,p=4$...

# 写进 DB
docker exec admin_postgres psql -U admin -d admin -c "
UPDATE users
   SET password_hash = '<上面的哈希>',
       password_changed_at = NOW()
 WHERE username = 'admin';
"
```

### 应急冻结账号

账号被盗 / 风控命中 / 暂停员工：

```sql
-- 冻结（status=0 禁用 / 2 锁定）
UPDATE users SET status = 2 WHERE username = 'compromised_user';
UPDATE members SET status = 2 WHERE username = 'bad_member';

-- Casbin 重建（冻结后该用户绑定的角色仍在，但 get_admin_user 会看 status 拒）
-- 直接重启任一 app 实例即可；或从后台改过 —— 此处建议顺手强制登出（见下一条）
```

### 强制登出某用户（吊销其所有 token）

按用户 id 把所有 jti 拉黑（需要 token 还没过期）：

```python
# 在运行 app 的 python shell 里跑
import asyncio
from app.core.redis import get_redis

async def force_logout_user(user_id: int):
    # 简化版：直接清对应 user 的所有 jti。实际我们没存"user_id → jti"反查索引，
    # 最稳的做法是让用户 last_login_at 之后的 token 全失效 —— 这需要再加
    # password_changed_at 判断。当前模板的替代：改密码即失效（所有 token 的
    # jti 都在 logout / password-change 时被加黑名单）。
    redis = get_redis()
    # flushall 过于激进；此处列出手动清法供参考
    pass

# 更实用的操作：
# 1. 在后台 admin 面板把用户密码强制重置（见下方），现有 JWT 不会立刻失效
#    但刷 refresh 时拿不到新 token
# 2. 若需立即失效：等 access token 自然过期（默认 15 min）；或把全局密钥轮换
#    （改 APP_SECRET_KEY 重启，所有 token 立即失效 —— 核爆按钮）
```

### 解锁被锁定账号

连续密码错 5 次后会被 `auth:lock:<type>:<identifier>` 锁定。清锁：

```bash
docker exec admin_redis redis-cli --scan --pattern 'auth:lock:*' | xargs -r docker exec -i admin_redis redis-cli DEL
# 或单个清
docker exec admin_redis redis-cli DEL "auth:lock:user:admin"
```

---

## RBAC / 权限

### 把超管权限临时授给某用户

```sql
-- 查超管角色 id
SELECT id FROM roles WHERE code = 'superadmin';
-- 假设 id=1

-- 把用户 42 绑定到超管
INSERT INTO user_roles (user_id, role_id) VALUES (42, 1)
  ON CONFLICT DO NOTHING;
```

完成后需要 Casbin 重建（新绑定对 enforcer 不可见）：

```bash
# 方法 1：改 app 代码走过的路径自动重建（调用任意 assign_roles_to_user）
# 方法 2：跑 seed.py 会触发重建（它的末尾有 rebuild_policies_from_db）
uv run python scripts/seed.py

# 方法 3：手动触发 Redis pub/sub（绕过 seed）
docker exec admin_redis redis-cli PUBLISH casbin:reload 1
```

### 排查"有角色但进不去某菜单"

```bash
# 1. 看这个用户绑了什么角色
docker exec admin_postgres psql -U admin -d admin -c "
SELECT u.username, r.code AS role
  FROM user_roles ur
  JOIN users u ON u.id = ur.user_id
  JOIN roles r ON r.id = ur.role_id
 WHERE u.username = '<target>';
"

# 2. 看这些角色被授权了哪些菜单
docker exec admin_postgres psql -U admin -d admin -c "
SELECT r.code AS role, m.code AS menu
  FROM role_menus rm
  JOIN roles r ON r.id = rm.role_id
  JOIN menus m ON m.id = rm.menu_id
 WHERE r.code IN ('admin', 'operator');  -- 按实际填
"

# 3. 看 casbin_rule 里实际生效的策略
docker exec admin_postgres psql -U admin -d admin -c "
SELECT ptype, v0 AS sub, v1 AS obj, v2 AS act FROM casbin_rule
 WHERE v0 IN (SELECT code FROM roles) OR v0 = '<user_id>'
 ORDER BY ptype, v0;
"
```

### 手动重建 Casbin 策略

```bash
docker exec admin_redis redis-cli PUBLISH casbin:reload 1
# 或：
uv run python -c "
import asyncio
from app.core.db import get_session_factory, dispose_engine
from app.rbac import rebuild_policies_from_db, dispose_enforcer

async def main():
    factory = get_session_factory()
    async with factory() as session:
        await rebuild_policies_from_db(session)
    await dispose_enforcer()
    await dispose_engine()

asyncio.run(main())
"
```

---

## 缓存 / Redis

### 清 Feature Flag 缓存

```bash
docker exec admin_redis redis-cli --scan --pattern 'featflag:*' | \
  xargs -r docker exec -i admin_redis redis-cli DEL
```

### 清通知通道缓存

```bash
docker exec admin_redis redis-cli --scan --pattern 'notif:channel:*' | \
  xargs -r docker exec -i admin_redis redis-cli DEL
```

### 一键全清 Redis

⚠️ 这会吹掉所有会话、限流计数、黑名单、缓存。谨慎。

```bash
docker exec admin_redis redis-cli FLUSHDB
```

---

## 数据库

### 备份 / 恢复

```bash
# 备份（custom format，支持选择性恢复）
docker exec admin_postgres pg_dump -U admin -Fc admin > backup_$(date +%Y%m%d_%H%M%S).dump

# 恢复到新库
docker exec -i admin_postgres pg_restore -U admin -d admin --clean --if-exists < backup.dump
```

生产建议：每天 `pg_dump` 打包到 S3 / OSS，保留 30 天。

### 回滚到上一版迁移

```bash
# 看当前版本
uv run alembic current

# 回退一步
uv run alembic downgrade -1

# 回到某特定版本
uv run alembic downgrade <revision_id>
```

**注意**：所有迁移都写了 `downgrade`（含 `DROP TYPE IF EXISTS`），能安全回退。但回退**会删掉对应版本引入的表 / 字段的数据**，先 `pg_dump`。

### 查询慢 SQL

```sql
-- 需要先开 pg_stat_statements（生产常标配）
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

SELECT query, calls, total_exec_time, mean_exec_time
  FROM pg_stat_statements
 ORDER BY total_exec_time DESC
 LIMIT 20;
```

---

## 通知 / 邮件

### 切换邮件后端（SMTP ↔ Resend）

进 `/admin/notification-channels`：

1. 禁用当前 `primary_email_smtp`（或 `primary_email_resend`）
2. 打开目标通道的编辑页，填 config JSON（SMTP host/pass 或 Resend api_key）
3. 保存后点"测试"，确认收到测试邮件
4. 启用目标通道
5. 业务代码都按 `send_notification.kiq("primary_email_smtp", ...)` 调，**code 不用改**

### 测试通道配置

Admin UI 右上角"测试"按钮 —— 会给当前通道发一条 subject="测试通知" 的消息。

也可以命令行：

```bash
uv run python -c "
import asyncio
from app.core.db import get_session_factory, dispose_engine
from app.services.notifications import send, NotificationPayload

async def main():
    factory = get_session_factory()
    async with factory() as session:
        result = await send(session, 'ops_telegram', NotificationPayload(
            subject='测试',
            body_text='cli 手动触发',
        ))
        print(result)
    await dispose_engine()

asyncio.run(main())
"
```

### 按类型整体关停（合规场景）

比如法务突然要求"停止所有邮件通知"：

```bash
# 走 Admin /admin/feature-flags 把 notify.email_smtp 和 notify.email_resend 都关
# 或直接改 DB：
docker exec admin_postgres psql -U admin -d admin -c "
UPDATE feature_flags SET enabled = FALSE WHERE code LIKE 'notify.email%';
"
# 清缓存让立即生效
docker exec admin_redis redis-cli --scan --pattern 'featflag:notify.*' | \
  xargs -r docker exec -i admin_redis redis-cli DEL
```

---

## 日志 / 可观测

### 按 request_id 查完整调用链

每个请求在 `access` 日志和下游的 log 里都带相同的 `request_id`：

```bash
# 从响应头拿 request_id（或 Sentry 事件详情里找）
docker logs admin_app 2>&1 | grep 'request_id=<xxx>'
```

OpenTelemetry 启用时（配了 `OTEL_EXPORTER_OTLP_ENDPOINT`），同一 trace_id 也能在
Jaeger / Tempo / SigNoz 里按 request_id 关联后端 + DB + Redis 所有 span。

### 查某用户的所有审计轨迹

```sql
SELECT created_at, action, target_type, target_id, ip, detail, meta
  FROM audit_logs
 WHERE actor_user_id = <uid>  -- 或 actor_username = '<name>'
 ORDER BY created_at DESC
 LIMIT 200;
```

`meta` 列含 before/after diff（如果是走 `log_change` 写的），JSON 字段
`meta->>'changes'` 可以过滤出具体改了哪些字段。

---

## 异步任务 / 定时任务

### Worker 没消费任务

症状：业务代码 `.kiq(...)` 入队后，任务永远 pending。

```bash
# 1. 确认 worker 容器在跑
docker ps | grep admin_worker
# 没有 → docker compose --profile app up -d worker

# 2. 看 worker 日志
docker logs --tail 100 admin_worker
# 找 "Exception" / "ChannelNotFound" / "connection refused" 等

# 3. 看 Redis 里的队列长度
docker exec admin_redis redis-cli LLEN taskiq:default

# 4. 看任务是否被注册了
docker exec admin_worker python -c "
from app.tasks import broker
print(list(broker._tasks.keys()))
"
# 若列表里没有你的任务名 → 你的任务文件没在 src/app/tasks/__init__.py 里 import
```

### Scheduler 没触发 cron

```bash
# 1. 确认 scheduler 容器在跑
docker ps | grep admin_scheduler
# 没有 → docker compose --profile app up -d scheduler

# 2. 看 scheduler 日志（应该每到 cron 时间点就打印入队）
docker logs --tail 50 admin_scheduler

# 3. cron 表达式对吗？
# schedule=[{"cron": "0 3 * * *"}]  ← 每天 UTC 03:00（注意时区）
# 想验证下次触发时间：docker exec admin_scheduler python -c "..."

# 4. 时区问题
docker exec admin_scheduler date   # 看容器时间
# 默认 UTC；要本地时区，Dockerfile 加 ENV TZ=Asia/Shanghai 重建
```

### 手动入队一个任务

排查用，强制跑一次看是否正常：

```bash
docker exec admin_app python -c "
import asyncio
from app.tasks.cleanup import cleanup_expired_reset_tokens

async def main():
    await cleanup_expired_reset_tokens.kiq()

asyncio.run(main())
"
```

### 查看失败任务

Taskiq 失败任务重试 3 次后归档（retry_on_error=True, max_retries=3）。没专门的 dead-letter 队列，但 worker 日志里 ERROR 级别会记录完整 traceback：

```bash
docker logs admin_worker 2>&1 | grep -A 20 "ERROR\|Exception"
```

如要更严谨的失败追踪，接 Sentry（worker 进程也会上报异常）。

---

## 站内信 / SSE

### SSE 连接建立后立即断开

症状：前端 `EventSource` 连上后马上 onerror。

```bash
# 1. 测试 SSE endpoint 能不能直连拿到事件（需要先登录拿 member_access_token）
curl -v -N http://localhost:8030/messages/stream \
    -H "Cookie: member_access_token=<你的 token>"
# 期望: 200 OK + Content-Type: text/event-stream
#       隔 30s 看到 ": keep-alive"

# 2. 若 302 到 /login → cookie 失效 / token 过期，重新登录

# 3. 若 200 但没心跳 → 看 app 日志
docker logs admin_app | grep "im.sse"
```

### Nginx 反代下 SSE 不工作

SSE 需要关闭代理的 buffering，否则响应一直卡着不下发：

```nginx
location /messages/stream {
    proxy_pass http://127.0.0.1:8030;
    proxy_buffering off;                # 关键
    proxy_read_timeout 24h;             # SSE 长连接
    proxy_set_header Connection "keep-alive";
}
```

应用端已加 `X-Accel-Buffering: no` header（[src/app/portals/client/views/messages.py](src/app/portals/client/views/messages.py)）作双保险。

### 手动给某会员发站内信

排查或临时补发：

```bash
docker exec admin_app python -c "
import asyncio
from app.core.db import get_session_factory, dispose_engine
from app.services.messages import send_to_member
from app.models.message import MessageLevel

async def main():
    factory = get_session_factory()
    async with factory() as session:
        await send_to_member(
            session,
            recipient_id=42,
            title='管理员消息',
            body='这是手动补发',
            level=MessageLevel.INFO,
        )
        await session.commit()
    await dispose_engine()

asyncio.run(main())
"
```

---

## 上线 / 部署

### 一键部署

```bash
# 开发侧打 tag（CI 自动 build & push 到 GHCR）
make release V=v1.2.3

# 服务器侧（/opt/admin 目录下）
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.3
```

[scripts/deploy.sh](../scripts/deploy.sh) 自动做：记回滚点 → 拉镜像 → 迁移 → 重启 app / worker / scheduler → `/health` 自检 60s → 不通过自动回滚。

详见 [docs/deployment.md](./deployment.md#日常发版一键部署)。

### 紧急回滚到上一版

```bash
# deploy.sh 会记录回滚点，但手动也能指定：
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.2
```

**如果涉及破坏性迁移**（删表 / 删字段 / 改类型），需要先 DB 回退：

```bash
# 回退一步迁移
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    run --rm --no-deps app alembic downgrade -1

# 再部署旧镜像
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.2
```

### 滚动重启不丢请求

单实例场景 deploy.sh 内部做的是**快速替换**（先起新再停旧，秒级切换）。多实例想零停机：

```bash
# 蓝绿：新开一个实例 + 流量切换
docker compose --profile app up -d --no-deps --scale app=2 app
# 等新实例 healthy 后
docker rm -f <old_container_id>
```

K8s 下用滚动更新 + readinessProbe 自动处理。

### 部署失败该怎么办

deploy.sh 健康检查失败会自动回滚，但 **DB 迁移**已经跑过了。排查步骤：

```bash
# 1. 看 app 容器为什么挂
docker logs admin_app 2>&1 | tail -100

# 2. 看 worker / scheduler 有没有异常
docker logs admin_worker 2>&1 | tail -50
docker logs admin_scheduler 2>&1 | tail -50

# 3. 看当前迁移版本对不对
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    run --rm --no-deps app alembic current
# 若升级后发现迁移本身有 bug → 手动 downgrade + 重新 release 修正版本

# 4. 核对新镜像的环境变量是否需要新字段
# （对照 .env.example 看是否有本次新增的 required 变量没填）
```

---

## 附录：演示数据清理

跑过 `make seed-demo` 后想清干净：

```sql
DELETE FROM user_roles
 WHERE user_id IN (SELECT id FROM users WHERE username LIKE 'demo_%');
DELETE FROM users WHERE username LIKE 'demo_%';
DELETE FROM members WHERE username LIKE 'demo_%';
DELETE FROM notices WHERE title LIKE '[demo]%';
DELETE FROM audit_logs WHERE action LIKE 'demo.%';
```
