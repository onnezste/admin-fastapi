# 架构说明 / Architecture

**本文档面向需要理解系统全貌的工程师（含 AI agent）**。读完后你应当能在脑子里画出整个系统的数据流、知道任何一个请求从进入到返回经过了哪些组件、以及关键抉择的"为什么"。

> **文档阅读策略（AI）**：按"整体拓扑 → 请求生命周期 → 关键子系统 → 关键抉择"分层组织。每张 ASCII 图下都有文字解释。做具体开发任务之前，建议先扫完"整体拓扑"和"请求生命周期"。

---

## 目录

1. [整体拓扑](#整体拓扑)
2. [请求生命周期](#请求生命周期)
3. [鉴权与 RBAC](#鉴权与-rbac)
4. [双 Portal 架构](#双-portal-架构)
5. [数据库层](#数据库层)
6. [缓存层](#缓存层)
7. [异步任务 + 定时任务](#异步任务--定时任务)
8. [通知分发系统](#通知分发系统)
9. [站内信 SSE](#站内信-sse)
10. [Feature Flag](#feature-flag)
11. [审计日志](#审计日志)
12. [观测性](#观测性)
13. [关键抉择与取舍](#关键抉择与取舍)

---

## 整体拓扑

### 运行时组件

```
┌──────────────────────────────────────────────────────────────────┐
│                          互联网 / 内网                             │
└──────────────────────────────────┬───────────────────────────────┘
                                   │
                        ┌──────────▼──────────┐
                        │   Nginx / Caddy     │  TLS 终止
                        │   (可选反代)          │  静态文件
                        └──────────┬──────────┘
                                   │
          ┌───────────┬────────────┼────────────┬───────────┐
          │           │            │            │           │
    ┌─────▼─────┐ ┌──▼─────┐ ┌────▼─────┐ ┌───▼───────┐ ┌─▼───────┐
    │ admin_app │ │ worker │ │scheduler │ │ postgres  │ │  redis  │
    │ (uvicorn) │ │(taskiq)│ │(taskiq)  │ │           │ │         │
    │  :8030    │ │  队列  │ │  cron    │ │   :5432   │ │ :6379   │
    └─────┬─────┘ └───┬────┘ └────┬─────┘ └───────────┘ └─────────┘
          │           │           │             ▲             ▲
          │           └───────────┴─────────────┤             │
          │                                     │             │
          └──────── SQL / Redis 双向 ─────────────┘             │
          └───────────── pub/sub ────────────────────────────┘
```

**每个组件角色**：

| 组件 | 进程 | 数量（单机）| 职责 |
|---|---|---|---|
| `admin_app` | uvicorn / gunicorn | 1+ | HTTP 服务：SSR（admin / client）+ JSON API |
| `admin_worker` | taskiq worker | 1+ | 消费 Redis 队列：发邮件、系统通知、清理任务等 |
| `admin_scheduler` | taskiq scheduler | 1 | 按 cron 把定时任务入队（不自己执行） |
| `admin_postgres` | postgres:16 | 1 | 持久化业务数据 |
| `admin_redis` | redis:7 | 1 | 缓存 + 队列 + pub/sub |

所有容器由 `docker compose` 编排；开发时 `app` / `worker` / `scheduler` 也可以用 `make dev` / `make worker` / `make scheduler` 在宿主机跑，共用同一 PG + Redis。

### 代码分层

```
src/app/
├── core/            基础设施层（config / db / redis / security / logging / i18n / telemetry）
├── models/          ORM 模型层（SQLModel 表 + 枚举）
├── schemas/         API schema 层（Pydantic 请求/响应）
├── repositories/    数据访问层（纯 SQL 查询）
├── services/        业务编排层（规则、事务边界、审计、异常）
├── middleware/      ASGI 中间件（CSRF、access log、security headers、error handlers）
├── rbac/            Casbin 强制器 + 策略同步
├── tasks/           Taskiq broker + 任务 + scheduler
├── api/
│   └── v1/
│       ├── endpoints/   JSON REST endpoint（移动端 / SPA / 第三方）
│       └── deps.py      JWT / current_user 依赖
└── portals/
    ├── admin/       后台 SSR（/admin/*，独立 deps / views / templates.py）
    └── client/      C 端 SSR（根路径，独立 deps / views / templates.py）
```

**核心原则**：
1. **下层不依赖上层**：repository 不能 import service，model 不能 import 任何上层
2. **portal 互不依赖**：admin / client 的 views 代码不能互 import；共享业务逻辑只能放 services/
3. **API 和 portal 共享 services**：同一业务改动，三条入口（admin / client / api）自动同步

---

## 请求生命周期

以 "管理员点击 /admin/users 列表页" 为例：

```
1. HTTP GET /admin/users?page=1&keyword=zhang
   │
   ▼
2. Uvicorn 接收 → ASGI scope 构造
   │
   ▼
3. 中间件栈（逆序）：
   ├─ CSRFMiddleware           (GET 豁免，只下发 csrftoken cookie)
   ├─ SecurityHeadersMiddleware (加 CSP / HSTS / X-Frame-Options)
   └─ AccessLogMiddleware      (记 request_id → structlog)
   │
   ▼
4. FastAPI 路由匹配：/admin/users → list_users(...)
   │
   ▼
5. Dependency Injection 执行：
   ├─ admin_require_perm("system:user")  → Casbin enforcer 校验
   │   ├─ 取 access_token cookie
   │   ├─ decode_token（JWT 验签）
   │   ├─ 检查是否被吊销（Redis jwt:revoked:<jti>）
   │   ├─ 查用户是否存在且 status=ACTIVE
   │   └─ enforcer.enforce(user_id, "system:user", "allow")
   │       ├─ Cold：load_policy() 从 DB casbin_rule 表
   │       └─ Warm：内存查找
   └─ get_session()  → async DB session
   │
   ▼
6. 视图函数 list_users 执行：
   ├─ user_repo.list_paginated(session, ...)  → 2 次 SQL（count + rows）
   ├─ _org_name_maps(session, items)          → 3 次 SQL（批查 dept/position/level）
   └─ dept_repo.list_for_select(session)      → 1 次 SQL
   │
   ▼
7. Jinja2 渲染：
   ├─ context_processor 注入（csrf_token / current_flash）
   └─ 模板继承：base.html → admin/_layout.html → admin/users/list.html
   │
   ▼
8. Response 构造 → 返回 HTMLResponse
   │
   ▼
9. 中间件栈（正序）补充响应头
   │
   ▼
10. Uvicorn 写回 TCP → 客户端
```

### POST 请求差异

```
... 1-3 步相同 ...
3. 中间件栈：
   ├─ CSRFMiddleware
   │   ├─ 读 body（urlencoded → 抽 csrf_token 字段 / multipart → 读 X-CSRF-Token header）
   │   ├─ 对比 Cookie 里的 csrftoken
   │   └─ 不匹配 → 直接返回 403 { "detail": "CSRF token 缺失或无效" }
   └─ ...
...
6. 视图函数：
   ├─ 接 Form 参数（FastAPI 自动解析）
   ├─ 构造 Pydantic schema（校验失败抛 422）
   ├─ 调 service.create_xxx(session, payload, operator_id=current.id)
   │   ├─ service 调 repo / 其他 service
   │   ├─ service 写 audit_log（同一 session）
   │   └─ service 不 commit
   ├─ await session.commit()  ← 视图统一 commit
   └─ return RedirectResponse("/admin/xxx", status_code=302)
...
```

---

## 鉴权与 RBAC

### 层级

```
  认证（Authentication）     ←── JWT 验证 + Cookie / Bearer
       │
       ▼
  用户状态检查              ←── 未软删 + status=ACTIVE + 未被吊销
       │
       ▼
  授权（Authorization）     ←── Casbin enforcer.enforce(sub, obj, act)
```

### JWT 流程

```
1. 登录：
   POST /admin/login  OR  POST /api/v1/auth/login
     └─ authenticate(session, username, password)
         ├─ get_by_username → Argon2 verify
         └─ 成功 → 返回 User

2. 发 token：
   ├─ access_token  (15 min, JWT HS256, jti / sub / type=access [, scope=member])
   └─ refresh_token (7 day,  JWT HS256, jti / sub / type=refresh)

3. Cookie 下发（SSR）：
   Set-Cookie: access_token=<jwt>;  HttpOnly; SameSite=Lax; Path=/
   Set-Cookie: refresh_token=<jwt>; HttpOnly; SameSite=Lax; Path=/api/v1/auth

4. 后续请求：
   Cookie 自动带回 → 中间件 decode_token → 查吊销 → 查用户 → 注入 request.state

5. 吊销：
   logout / 改密 / 管理员停用 → 把 jti 加入 Redis SET jwt:revoked:<jti> (TTL = token 剩余寿命)
```

### Scope（防 admin/member 混用）

两个 portal 的用户完全独立：
- `users` 表 vs `members` 表
- Cookie 名：`access_token` vs `member_access_token`
- JWT extra claim：`scope` 字段标记来源

这样即使 admin cookie 被偷偷丢到 C 端 path，也通不过 `scope` 校验，反之亦然。

### Casbin 模型

位置：[src/app/rbac/model.conf](../src/app/rbac/model.conf)

```
[request_definition]
r = sub, obj, act

[policy_definition]
p = sub, obj, act, eft

[role_definition]
g = _, _

[policy_effect]
e = some(where (p_eft == allow))

[matchers]
m = g(r.sub, p.sub) && (p.obj == r.obj || p.obj == "*") && (p.act == r.act || p.act == "*")
```

**语义**：
- `p, admin, system:user, allow` — 角色 admin 对模块 system:user 有权
- `p, superadmin, *, allow` — 超管通配
- `g, 42, admin` — 用户 id=42 属于 admin 角色

### 策略存储

```
users        roles        menus
  │            │            │
  └── user_roles ──┐        │
                   ▼        │
                 casbin_rule
                   ▲        │
  │            └── role_menus ─┘
  │
  └── 权限改动 → repository / service 操作表 → rebuild_policies_from_db(session)
                                                    ↓
                                                重建 casbin_rule 表内容
                                                    ↓
                                                PUBLISH casbin:reload
                                                    ↓
                                              （所有 app 实例订阅）
                                                    ↓
                                                 load_policy() 刷内存
```

### Redis pub/sub 热重载

多实例部署场景，A 实例改了权限要让 B 实例也立刻生效：

```python
# src/app/rbac/enforcer.py

RELOAD_CHANNEL = "casbin:reload"

async def publish_reload():
    await redis.publish(RELOAD_CHANNEL, "1")

async def run_reload_watcher():
    pubsub = redis.pubsub()
    await pubsub.subscribe(RELOAD_CHANNEL)
    async for msg in pubsub.listen():
        if msg["type"] == "message":
            enforcer = await get_enforcer()
            await enforcer.load_policy()
```

`app.main.lifespan` 启动时拉起 `run_reload_watcher` 协程，整个应用生命周期订阅频道。

---

## 双 Portal 架构

### 为什么两个 portal

B 端内部管理和 C 端用户门户的需求**完全不同**：
- 权限模型：B 端 RBAC（多角色），C 端"会员/游客"两级
- UI 风格：B 端后台灰深，C 端品牌明亮
- 鉴权强度：B 端需要审计 + 短 token，C 端允许长期 refresh
- 业务风险：B 端泄露 = 数据被删；C 端泄露 = 单用户信息泄露

**合成一个 portal 就要到处 `if is_admin(...)`，难维护**。单独两套 portal 更清晰。

### 分离 vs 共享

```
           ┌─────────────────┐  ┌─────────────────┐
           │  portals/admin/ │  │ portals/client/ │    ← 完全独立
           │   deps.py       │  │   deps.py       │
           │   views/*.py    │  │   views/*.py    │
           │   templates.py  │  │   templates.py  │
           │   redirects.py  │  │                 │
           └────────┬────────┘  └────────┬────────┘
                    │                    │
                    └──────────┬─────────┘
                               ▼
                    ┌──────────────────────┐
                    │    services/         │    ← 共享
                    │    repositories/     │
                    │    models/           │
                    │    schemas/          │
                    └──────────────────────┘
```

**Rule**：portal 之间**绝不**互相 import。所有共享逻辑下放到 service 层。

### 挂载顺序（main.py）

```python
app.include_router(v1_router)        # /api/v1/*
app.include_router(admin_router)     # /admin/*
app.include_router(client_router)    # 根路径（占 /）   ← 必须最后挂
```

client 占根路径，所以**必须最后挂**，否则会吞掉 `/admin/*` 和 `/api/*` 的请求。

---

## 数据库层

### 引擎

```
asyncpg (async PG 驱动)
  │
  ▼
SQLAlchemy 2.x async engine
  │
  ▼
async_sessionmaker
  │
  ▼
get_session() → FastAPI 依赖 → 每请求一个 session，自动关闭
```

连接池默认 `pool_size=10, max_overflow=20, pool_pre_ping=True`（见 [src/app/core/db.py](../src/app/core/db.py)）。

### ORM 基类

所有业务表继承 `AuditedModel`（[src/app/models/base.py](../src/app/models/base.py)）：

```
AuditedModel = PKMixin + AuditMixin + SoftDeleteMixin

字段:
  id            : BigInt PK
  created_at    : timestamptz  (default now UTC)
  updated_at    : timestamptz  (onupdate now UTC)
  created_by_id : BigInt FK → users.id, nullable
  updated_by_id : BigInt FK → users.id, nullable
  deleted_at    : timestamptz, nullable, indexed   ← 软删标记
```

### 软删策略

- **deleted_at 非 NULL = 已删除**（保留谁在何时删）
- **repository 层必须显式过滤**：`.where(col(X.deleted_at).is_(None))`
- **不做自动过滤**：避免隐式 WHERE 让人看不清 SQL（引入 bug 更容易）
- **unique 约束**：对软删存在 + 未删的判断，username_exists() 等要扫**全部行**（含已删），否则"用户名被软删后再注册同名"会跳过唯一约束

### 事务边界

```
View 层
  ├─ session = get_session()（依赖注入）
  ├─ service.do_something(session, ...)
  │    └─ service 只 flush，不 commit
  ├─ await session.commit()  ← 统一在 view 层
  └─ return ...
```

**Rule**：**service 不 commit**。原因：
1. 让 view 可以组合多个 service 调用在一个事务里
2. 让出错时整体回滚，不会"日志写了但用户没建"
3. 唯一例外：`audit.log_independent()` 用独立 session + 自己 commit（登录失败场景，因为主事务会回滚）

### 迁移

- **Alembic**：`alembic/versions/YYYYMMDD_HHMM_<hash>_<msg>.py`
- **autogenerate**：`make db-revision MSG="..."`
- **手工检查后 apply**：`make db-migrate`
- **`downgrade` 必须可跑**

---

## 缓存层

Redis 是多用途缓存 + 队列 + pub/sub。key 前缀规划：

```
rl:<scope>:<identity>              限流计数
verify:<purpose>:code:<addr>       验证码
verify:<purpose>:cd:<addr>         验证码冷却锁
verify:<purpose>:tries:<addr>      验证码错误次数
auth:lock:<type>:<identifier>      账号锁定
featflag:<code>                    Feature Flag 缓存
notif:channel:<code>               通知通道缓存
im:member:<id>                     站内信 pub/sub（定向）
im:broadcast                       站内信 pub/sub（广播）
casbin:reload                      RBAC 热重载 pub/sub
jwt:revoked:<jti>                  Token 黑名单
```

**新加缓存**：选唯一前缀，避免和上表冲突。

### 缓存失效策略

| 类型 | 失效方式 |
|---|---|
| Feature Flag | TTL 60s + 主动 `invalidate(code)` 在管理员改开关时调 |
| 通知通道 | TTL 60s + 主动 `invalidate(code)` 在管理员保存通道时调 |
| JWT 黑名单 | TTL = token 剩余寿命（不需要主动清） |
| 限流 | TTL = 窗口时长 |
| 验证码 | TTL = 10 min |

---

## 异步任务 + 定时任务

### Taskiq 拓扑

```
业务代码
  └─ task.kiq(args...)    ← 把参数序列化入队
      │
      ▼
   Redis List Queue          "taskiq:default"
      │
      ▼
   admin_worker 容器
      └─ broker.register_task(...) 的任务注册
      └─ 从队列 BLPOP 拿到消息 → await 任务函数
          ├─ 成功 → 标完成，确认消息
          └─ 失败 + retry_on_error=True → 重入队，指数退避
```

### 两种 broker

| 场景 | Broker | 行为 |
|---|---|---|
| `pytest` 测试 | `InMemoryBroker` | `kiq` 等于同步 `await` 任务函数 |
| 其他（dev/prod） | `ListQueueBroker(redis)` | 真异步队列 |

自动切换逻辑见 [src/app/tasks/broker.py](../src/app/tasks/broker.py)：
```python
if "pytest" in sys.modules:
    return InMemoryBroker()
return ListQueueBroker(url=redis_url, queue_name="default")
```

### Scheduler

Taskiq scheduler 是独立进程：**不执行任务**，只负责按 cron 定时往队列里 push 消息。worker 进程去消费。

```
admin_scheduler 容器（1 个就够）
  └─ LabelScheduleSource 扫描 broker 里所有带 schedule label 的任务
  └─ 每秒检查：符合 cron 的 → broker.kiq(...)
                │
                ▼
           Redis Queue
                │
                ▼
           admin_worker 拿来执行
```

当前已注册的 cron：

| 任务 | cron | 做什么 |
|---|---|---|
| `cleanup.expired_reset_tokens` | `0 * * * *`（每小时整点） | 删除过期 `password_reset_tokens` |
| `cleanup.old_audit_logs` | `30 3 * * *`（每天 03:30） | 删除 90 天前审计日志 |

### 时区

cron 按 worker 容器时区解释。容器默认 UTC。如要 Asia/Shanghai，Dockerfile 里 `ENV TZ=Asia/Shanghai`。

---

## 通知分发系统

### 目标

一套 API 支持多种"外发通知"：邮件（SMTP / Resend）、Telegram、WhatsApp、Webhook。业务代码不关心走哪个后端，**配置在后台改，代码不动**。

### 组件关系

```
                 业务代码
                     │
                     ▼
         send_notification.kiq(channel_code, payload_dict)    (Taskiq)
                     │
                     ▼
          worker 执行 send(session, code, payload)
                     │
                     ▼
      ┌──── dispatcher.py ────┐
      │  1. 查通道（DB + Redis cache 60s）
      │  2. Feature Flag notify.<type> 检查
      │  3. 通道 enabled 检查
      │  4. 选 backend 分派
      └──────┬────────────────┘
             │
      ┌──────┴──────┬──────┬──────┬──────┐
      ▼             ▼      ▼      ▼      ▼
 email_smtp   email_resend telegram whatsapp webhook
  (aiosmtp)   (httpx)      (httpx)  (httpx)  (httpx)
```

### 通知通道表（`notification_channels`）

| 字段 | 说明 |
|---|---|
| `code` | 业务代码引用（如 `primary_email_resend`） |
| `name` | 人类可读名字 |
| `type` | `EMAIL_SMTP` / `EMAIL_RESEND` / `TELEGRAM` / `WHATSAPP` / `WEBHOOK` |
| `enabled` | 开关（禁用 = dispatcher 拒发） |
| `config` | JSON：每种 type 的 schema 不同，见各 backend docstring |
| `description` / `sort_order` | 展示用 |

后台 `/admin/notification-channels` 编辑。支持测试按钮。

### 三层闸门

```
send_notification.kiq(code, payload)
  │
  ▼
[闸门 1] Feature Flag notify.<type> 启用？
  │   NO  → 抛 ChannelTypeDisabledError
  ▼
[闸门 2] 通道存在 + enabled？
  │   NO  → 抛 ChannelNotFoundError
  ▼
[闸门 3] backend.send() 执行
  │   异常 → 抛 NotificationError（Taskiq 自动重试 3 次）
  ▼
成功
```

### 业务代码发通知

```python
from app.services.notifications.base import NotificationPayload
from app.tasks.notify import send_notification

payload = NotificationPayload(
    subject="订单已发货",
    body_html="<p>您的订单 #123 已发货</p>",
    body_text="您的订单 #123 已发货",
    to="user@example.com",
)
await send_notification.kiq(
    channel_code="primary_email_resend",
    payload_dict=payload.to_dict(),
)
```

### 系统事件 hook

[src/app/services/system_notify.py](../src/app/services/system_notify.py) 提供另一套入口：
```python
await system_notify.notify_event("admin.login.failure", "...", extra={...})
```
读 `SYSTEM_NOTIFY_CHANNELS` 环境变量（如 `ops_telegram,alerts_webhook`），**fan-out** 到所有配置的通道。用于登录 / 注册 / 敏感操作的系统告警。

---

## 站内信 SSE

### 拓扑

```
业务代码
  └─ services.messages.send_to_member(session, recipient_id=42, title="...", ...)
       │
       ├─ 1. 入库 messages 表（事务随业务 commit）
       └─ 2. redis.publish("im:member:42", json)
                                    │
                                    ▼
                      所有 app 实例的 pubsub 订阅器
                                    │
                                    ▼
                          某会员的 EventSource 连接
                                    │
                                    ▼
                       浏览器收到 event → JS 弹 toast + badge + 1
```

### 双频道

- `im:member:{id}`：定向消息
- `im:broadcast`：广播消息

每个 SSE 连接**同时订阅两个频道**。

### SSE Endpoint

[src/app/portals/client/views/messages.py](../src/app/portals/client/views/messages.py)

```python
@router.get("/messages/stream")
async def sse_stream(request: Request, current: CurrentMember):
    async def event_stream():
        async for chunk in msg_service.subscribe(member_id):
            if await request.is_disconnected():
                break
            yield chunk
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
```

**关键点**：
- 30s 无事件时 yield 一条 `: keep-alive` 注释，防止代理把连接当死链断
- 客户端断开 → asyncio 抛 CancelledError → 清理 pubsub 订阅
- `X-Accel-Buffering: no` header 让 Nginx 不缓冲 SSE 流

### 广播消息的已读

广播不给每个会员复制一份。而是**插入 `message_reads` 表标记某会员读过某广播**，查询时 outer-join 判断未读。

### 容量

单进程几千 SSE 连接 OK（asyncio epoll）。再多：
- Uvicorn 换 gunicorn `-w N`
- Redis pub/sub 负载：每条消息 × N 实例 × M 会员，注意监控

---

## Feature Flag

位置：[src/app/services/feature_flag.py](../src/app/services/feature_flag.py) + `feature_flags` 表。

### 判定顺序

```
is_enabled(session, "dashboard.beta", user_id=42)
  │
  ├─ 1. Redis 缓存读（featflag:dashboard.beta）
  │     HIT  → 用缓存
  │     MISS → 查 DB，写 60s 缓存
  ├─ 2. flag.enabled == False → 返 False
  ├─ 3. flag.rollout == 100  → 返 True
  ├─ 4. flag.rollout == 0    → 返 False
  └─ 5. 按 user_id hash 决定
        hash(user_id + flag_code) % 100 < rollout   → 返 True
                                            else    → 返 False
```

**Rule**：同一用户的同一 flag 在 rollout 不变时**结果稳定**（便于 A/B 分组分析）。

### 业务代码用法

```python
from app.services.feature_flag import is_enabled

if await is_enabled(session, "dashboard.beta", user_id=current.id):
    # 新版 dashboard 体验
else:
    # 老版兜底
```

### 整体关停（合规场景）

通知类 Feature Flag（`notify.email_smtp` 等）可在后台一键关掉，dispatcher 立即拒发。通道本身无需改。

---

## 审计日志

### 设计原则

- **只追加（append-only）**：业务代码**不允许**更新 / 删除 audit_log 行
- **action code** 统一格式 `domain.verb`（如 `user.update`）
- **meta JSON** 存结构化 diff（before / after / changes）
- **独立 commit 能力**：登录失败场景主事务回滚但审计要留痕

### 两种写入入口

| 场景 | 函数 | 特点 |
|---|---|---|
| 与业务同事务 | `audit.log(session, ...)` | 业务回滚 = 审计回滚（一致） |
| 独立 commit | `audit.log_independent(...)` | 自己开 session + commit（登录失败等） |

### 变更日志（log_change）

[src/app/services/audit_diff.py](../src/app/services/audit_diff.py) 提供便捷 API：

```python
before = snapshot(user)
user.status = UserStatus.DISABLED
...
await log_change(
    session,
    action="user.disable",
    target_type="user",
    target_id=user.id,
    before=before,
    after=snapshot(user),
    actor_user_id=operator_id,
)
# meta 会自动 diff 出 {"changes": {"status": {"before": 1, "after": 0}}}
```

### 查询

后台 `/admin/audit-logs` 提供：关键字 / 动作 / 操作者 / 目标 / 时间范围过滤 + CSV/Excel 导出 + 详情页看 meta JSON。

### 定期清理

scheduler cron `cleanup.old_audit_logs` 每天 03:30 删除 90 天前数据。

---

## 观测性

### 三驾马车

```
结构化日志 (structlog)     异常 (Sentry)         指标 (Prometheus)
        │                      │                      │
        │                      │                      │
        ▼                      ▼                      ▼
  stdout → docker logs    sentry.io UI         /metrics endpoint
        │                                            │
        ▼                                            ▼
    Loki / ELK                              Prometheus 抓取
                                                     │
                                                     ▼
                                               Grafana 面板

分布式追踪 (OpenTelemetry, 可选)
        │
        ▼
   Tempo / Jaeger / SigNoz → Grafana 关联
```

### 关联机制

**同一请求的 request_id 贯穿所有三个系统**：
- 日志里：`request_id=abc123`
- Sentry 事件的 tags: `{"request_id": "abc123"}`
- Prometheus：不跟 request_id（是聚合指标）
- OpenTelemetry span 的 `request.id` 属性

### 配置点

| 组件 | 开关环境变量 | 未配置时 |
|---|---|---|
| structlog | 默认开 | 日志输出 stdout |
| Sentry | `SENTRY_DSN` | SDK 空转，无副作用 |
| Prometheus | 默认开 | `/metrics` 可访问 |
| OpenTelemetry | `OTEL_EXPORTER_OTLP_ENDPOINT` | SDK 空转 |

---

## 关键抉择与取舍

### 1. 为什么 SSR + HTMX + Alpine，不 SPA

**优点**：
- 后台业务大多是表单 + 表格，SSR 够用且开发极快
- 一套技术栈覆盖后台 + C 端（不用再维护 React 工程）
- HTMX 局部刷新体验接近 SPA；Alpine 处理轻交互够了
- SEO 友好（C 端尤其需要）
- 没有 Node 构建，前端资源零侵入（vendor js / css 走 StaticFiles）

**代价**：
- 复杂交互（拖拽画布、实时协作）不友好，建议单独起 SPA 子应用
- 前后端耦合：后端改模板需要理解前端

### 2. 为什么 JWT HttpOnly Cookie 而不 LocalStorage

- LocalStorage 可被 JS 读 → XSS 风险暴涨
- HttpOnly Cookie JS 读不到，配合 SameSite=Lax 防 CSRF
- 代价：必须另做 CSRF 防护（中间件负责）

### 3. 为什么 Casbin 而不自己写权限判定

- 已成熟：PetriDish / Layer model / 灵活扩展
- 支持通配 `*` + 角色继承
- DB 适配器直接用现成库
- 权限需求变复杂时（ABAC / ReBAC）能无缝升级

### 4. 为什么 SQLModel + SQLAlchemy 而不纯 SQLAlchemy

- SQLModel = Pydantic + SQLAlchemy，model 和 schema 少写一半
- 简单查询走 SQLModel API；复杂查询回落 SQLAlchemy Core（支持）

### 5. 为什么 Taskiq 而不 Celery / Arq

- Taskiq async-native，和 FastAPI 同生态
- Celery 太重（serializer 切来切去、sync 内核）
- Arq 维护活跃度比 Taskiq 低

### 6. 为什么 SSE 而不 WebSocket 做站内信

- SSE 单向推（服务端 → 客户端）正好符合站内信场景
- SSE 走 HTTP，支持 Cookie 鉴权零改造
- SSE 原生自动重连
- WebSocket 双向全能，但我们不需要客户端推上来（那个场景走普通 POST 就够）

### 7. 为什么 Redis 既做缓存、队列、pub/sub

- 单机场景一条 Redis 顶住万级 qps 够用
- 三个角色 key 前缀不冲突（`rl:` / `taskiq:` / pub/sub 频道）
- 代价：Redis 挂了整个应用降级（缓存失效、任务堆积、pub/sub 断）
- 生产大流量场景可拆：缓存 Redis / 队列 Redis / pub/sub Redis

### 8. 为什么双 portal 不合一

已在 [双 Portal 架构](#双-portal-架构) 说过。核心：权限模型 / UI / 业务风险差异大，合一后到处 `if is_admin`，不如分家。

### 9. 为什么用 Alembic 而不 SQLModel 自带迁移

- SQLModel 没有"像样的"迁移工具
- Alembic 是 SQLAlchemy 生态标配，成熟稳定，autogenerate 够好

### 10. 为什么 openpyxl 而不 pandas

- 导出 / 导入只需简单 excel 读写，不要 pandas 的大锤
- pandas 包太大（100 MB+），容器体积难受
- openpyxl 3MB 左右，纯 Python，足够

### 11. 为什么 Pillow 做图片

- Python 图片事实标准，无替代品
- `anyio.to_thread.run_sync` 包一下异步调用
- EXIF 旋转 / 压缩 / 缩略图一把梭

### 12. 为什么 argon2id 不 bcrypt

- argon2id 是现代密码哈希的首选（OWASP 推荐）
- 抗 GPU / ASIC 攻击比 bcrypt 强
- `passlib[argon2]` 稳定成熟

### 13. 为什么 CSRF middleware 手写不用 starlette-csrf

- starlette-csrf 对 multipart 支持不好（也不支持 body 重放给下游）
- 本项目特殊需求：middleware 读 body 后**必须回放**给下游（否则 FastAPI 拿到空 body）
- 自己写 ASGI middleware + 70 行搞定

### 14. 为什么 `unsafe-eval` 在 CSP 里

- Alpine.js 标准构建用 `new Function()` 解析表达式 → 必须 `unsafe-eval`
- 替代方案：Alpine 的 CSP 构建（但表达式受限，不支持对象字面量）
- 本项目选择标准构建 + `unsafe-eval`，配合严格的其他 CSP 指令平衡安全 / 体验

---

## 相关文档

- [二开指南](./development.md) — 如何新增业务模块
- [部署指南](./deployment.md) — 从零部署到生产
- [运维手册](./runbook.md) — 应急场景速查
- [项目 README](../README.md) — 总览
