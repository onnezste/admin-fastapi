# 部署指南 / Deployment Guide

**本文档面向运维工程师（含 AI agent）**。读完后你应当能从零开始在新服务器上部署本项目，日常发版，应急回滚，并做基本监控。

> **文档阅读策略（AI）**：按"整体架构 → 服务器前置 → 首次部署 → 日常发版 → 回滚 → 运维"顺序组织。遇到具体问题直接跳相应小节即可。每个步骤都给**具体命令**（可直接执行），不是伪代码。

---

## 目录

1. [部署架构](#部署架构)
2. [环境变量清单](#环境变量清单)
3. [服务器前置准备](#服务器前置准备)
4. [首次部署](#首次部署)
5. [日常发版（一键部署）](#日常发版一键部署)
6. [紧急回滚](#紧急回滚)
7. [监控 / 日志](#监控--日志)
8. [数据备份 / 恢复](#数据备份--恢复)
9. [密钥轮换](#密钥轮换)
10. [容量规划](#容量规划)
11. [TLS / HTTPS](#tls--https)
12. [CI/CD 流程](#cicd-流程)
13. [常见故障排查](#常见故障排查)

---

## 部署架构

### 生产拓扑（推荐）

```
Internet
   │
   ▼
[Nginx / Caddy]  ← TLS 终止 + 静态文件 + 反代
   │
   ▼
[admin_app:8030]  ← FastAPI / uvicorn，可横向扩展
   │
   ├──→ [admin_postgres:5432]   持久化（带卷）
   ├──→ [admin_redis:6379]      缓存 + 队列 + pub/sub
   │
[admin_worker]    ← Taskiq worker，消费 Redis 队列
[admin_scheduler] ← Taskiq scheduler，定时入队
```

所有容器由 `docker-compose` 管理，重启策略 `unless-stopped`，OOM 自动恢复。

### 镜像仓库

- **源**：GitHub Container Registry (`ghcr.io/<owner>/<repo>`)
- **tag**：CI 按 semver 自动打 `v1.2.3` / `1.2` / `1` / `latest`
- **触发**：`git tag v1.2.3 && git push --tags` → [.github/workflows/release.yml](../.github/workflows/release.yml) 自动跑

---

## 环境变量清单

所有配置走 `.env` 文件（本地）或环境变量（容器）。定义在 [src/app/core/config.py](../src/app/core/config.py)。

### 必填（没有会启动失败）

| 变量 | 生产值示例 | 说明 |
|---|---|---|
| `APP_SECRET_KEY` | `<openssl rand -hex 32>` | JWT 签发 + CSRF 密钥；**必须 ≥ 32 字节随机**；**泄露 = 立刻轮换重启** |
| `POSTGRES_HOST` | `postgres`（容器内）/ 真实 host（宿主机） | PG 主机名 |
| `POSTGRES_DB` | `admin` | 数据库名 |
| `POSTGRES_USER` | `admin` | 用户名 |
| `POSTGRES_PASSWORD` | `<strong random>` | 密码 |
| `REDIS_HOST` | `redis` / 真实 host | Redis 主机名 |

### 环境开关

| 变量 | 默认 | 说明 |
|---|---|---|
| `APP_ENV` | `development` | `development` / `staging` / `production` |
| `APP_DEBUG` | `false` | 生产必须 `false` |
| `APP_HOST` | `127.0.0.1` | 容器里设 `0.0.0.0` |
| `APP_PORT` | `8030` | 对外端口 |

### 可观测性

| 变量 | 说明 |
|---|---|
| `SENTRY_DSN` | 空串不启用；配置后异常自动上报 |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.1`（生产可调低） |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | 空串不启用；配 `tempo:4317` 等开启分布式追踪 |

### 邮件

| 变量 | 说明 |
|---|---|
| `MAIL_BACKEND` | `console`（dev）/ `smtp`（prod 传统）/ `noop`（测试） |
| `MAIL_SMTP_HOST` / `_PORT` / `_USER` / `_PASSWORD` / `_USE_SSL` | SMTP 用 |
| `MAIL_FROM` / `MAIL_FROM_NAME` | 发件人 |

> **注**：`MAIL_BACKEND=smtp` 是老路径；**推荐走通知通道**（`/admin/notification-channels`）动态配置 Resend / SMTP，业务代码统一走 `send_notification.kiq(...)`，不用重启换后端。

### 站点 URL（邮件里的链接拼接）

| 变量 | 说明 |
|---|---|
| `SITE_URL` | 如 `https://admin.yourdomain.com`；密码重置邮件链接前缀 |

### 文件上传

| 变量 | 说明 |
|---|---|
| `UPLOAD_DIR` | 本地根目录；相对路径基于项目根 |
| `UPLOAD_MAX_MB` | 单文件上限（1-100） |
| `UPLOAD_URL_PREFIX` | 对外 URL 前缀，和 StaticFiles mount 对齐 |
| `UPLOAD_BACKEND` | `local` / `s3` |
| `S3_ENDPOINT_URL` / `S3_REGION` / `S3_BUCKET` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` | S3 兼容后端配置（MinIO / R2 / OSS） |
| `S3_PUBLIC_URL_BASE` | 公开桶前缀；留空则返回 presigned URL |

### JWT

| 变量 | 默认 | 说明 |
|---|---|---|
| `JWT_ALGORITHM` | `HS256` | 对称签名；改 RS256 需配合 `APP_SECRET_KEY` 换公私钥对 |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | 短期失效 |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | 支持静默续签 |

### 系统事件通知

| 变量 | 说明 |
|---|---|
| `SYSTEM_NOTIFY_CHANNELS` | 逗号分隔通道 code 列表，如 `ops_telegram,alerts_webhook`；空 = 不发 |

### OAuth

| 变量 | 说明 |
|---|---|
| `OAUTH_GITHUB_CLIENT_ID` / `_SECRET` | GitHub OAuth 应用 |
| `OAUTH_WECHAT_APP_ID` / `_SECRET` | 微信开放平台 |

### 生产 `.env` 最小集（示例）

```dotenv
APP_NAME=你的站点
APP_ENV=production
APP_DEBUG=false
APP_HOST=0.0.0.0
APP_PORT=8030
APP_SECRET_KEY=<openssl rand -hex 32 的输出>

POSTGRES_HOST=postgres
POSTGRES_PORT=5432
POSTGRES_DB=admin
POSTGRES_USER=admin
POSTGRES_PASSWORD=<强随机>

REDIS_HOST=redis
REDIS_PORT=6379

SITE_URL=https://admin.yourdomain.com

SENTRY_DSN=<如有>
SYSTEM_NOTIFY_CHANNELS=alerts_webhook
```

---

## 服务器前置准备

### 1. 系统要求

- **Linux**：Ubuntu 22.04+ / Debian 12+ / CentOS Stream 9+ 均可
- **内存**：最低 2GB（PG 吃一半），推荐 4GB
- **磁盘**：10GB+（镜像 + PG 数据）
- **CPU**：1 核起步，2 核舒服

### 2. 装 Docker + Compose v2

```bash
# Ubuntu / Debian
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker

# 验证版本（需要 compose v2.24+ 支持 !reset tag）
docker --version
docker compose version
```

### 3. 克隆项目到服务器

仓库里只需要 `docker-compose.yml` / `docker-compose.prod.yml` / `scripts/deploy.sh` / `.env.example`。

```bash
sudo mkdir -p /opt/admin && sudo chown $USER:$USER /opt/admin
git clone <你的仓库 URL> /opt/admin
cd /opt/admin
```

> **可选**：如果你只想要部署工件（不想把完整代码丢服务器），可以在 CI 里额外生成一个 `deploy.tar.gz` artifact 包含上述 4 个文件；这里为简洁直接 clone。

### 4. 写 `.env`

```bash
cp .env.example .env
vi .env  # 按 [环境变量清单](#环境变量清单) 填
chmod 600 .env  # 敏感文件，权限收紧
```

**Rule**：`APP_SECRET_KEY` **必须换**，不能用 .env.example 的默认值。生成方法：
```bash
openssl rand -hex 32
```

### 5. 登录 GHCR（如果镜像是 private）

```bash
# 在 GitHub 生成 PAT (classic)，勾 read:packages
echo "$GH_PAT" | docker login ghcr.io -u <你的 GitHub 用户名> --password-stdin
```

Public 镜像不需要登录。

### 6. 开防火墙

```bash
# 只开 80 / 443 / 22，其他封死
sudo ufw allow 22,80,443/tcp
sudo ufw enable
```

- 8030（app 内部端口）不应对外暴露，由 Nginx / Caddy 反代
- 5432 / 6379（PG / Redis）同样不对外

---

## 首次部署

### 1. 准备镜像 tag

假设项目已推过 tag `v1.0.0`，CI 已构建完成，镜像在 `ghcr.io/youorg/admin:v1.0.0`。

```bash
cd /opt/admin
export DOCKER_IMAGE=ghcr.io/youorg/admin:v1.0.0
```

### 2. 拉 postgres + redis

```bash
docker compose up -d postgres redis
# 等 healthy
until docker exec admin_postgres pg_isready -U admin -d admin; do sleep 1; done
```

### 3. 跑首次迁移

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    run --rm --no-deps app alembic upgrade head
```

### 4. 灌种子数据

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    run --rm --no-deps app python scripts/seed.py
```

输出应看到：
```
✅ seed 完成
```

### 5. 起 app + worker + scheduler

```bash
DOCKER_IMAGE=ghcr.io/youorg/admin:v1.0.0 \
    docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    up -d app worker scheduler
```

### 6. 自检

```bash
# 健康端点
curl -fsS http://localhost:8030/health
# {"status":"ok"}

# 容器状态都 healthy
docker compose ps
```

### 7. 登录后台改默认密码

```
http://<你的域名>/admin/login
  admin / admin123   ← 默认，首次登录**必须立即改**
```

### 8. 配置通知通道（如需）

[/admin/notification-channels](http://你的域名/admin/notification-channels) → 启用并填 Resend / SMTP / TG / WA / Webhook 的 `config` JSON。

---

## 日常发版（一键部署）

### 发版流程

**开发方（你）**：
```bash
# 1. 打 tag
make release V=v1.2.3

# 这等同于：
git tag -a v1.2.3 -m "release v1.2.3"
git push origin v1.2.3
```

推 tag 后，GitHub Actions 的 [release.yml](../.github/workflows/release.yml) 会自动：
1. 登录 GHCR
2. 构建 Docker 镜像
3. 推到 `ghcr.io/<owner>/<repo>:v1.2.3` + `:1.2` + `:1` + `:latest`
4. 通知完成

### 服务器侧

```bash
cd /opt/admin
git pull                # 拉最新 compose 配置（若有变更）
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.3
```

**或直接跑脚本**：
```bash
DOCKER_IMAGE=ghcr.io/youorg/admin:v1.2.3 ./scripts/deploy.sh
```

[scripts/deploy.sh](../scripts/deploy.sh) 会自动执行：
1. 记下当前 running 镜像（作为回滚点）
2. `docker pull` 拉新镜像
3. 起 postgres + redis
4. 跑 `alembic upgrade head`
5. 滚动重启 `app` / `worker` / `scheduler`
6. `/health` 自检 60s
7. 通过 → 完成；不通过 → **自动回滚**到旧镜像

### 成功输出示例

```
==> 回滚点: ghcr.io/youorg/admin:v1.2.2
==> 目标镜像: ghcr.io/youorg/admin:v1.2.3
==> 拉取镜像…
==> 确保 postgres + redis 就绪…
==> 执行 Alembic 迁移…
==> 滚动重启 app / worker / scheduler…
==> 等待 /health 健康 (20 × 3s)…
==> 健康检查通过 (尝试 2)
==> ✅ 部署成功：ghcr.io/youorg/admin:v1.2.3
```

### 失败输出示例

```
✗ 健康检查未通过，开始回滚…
==> 回滚到 ghcr.io/youorg/admin:v1.2.2 完成；请排查新版本问题
```

此时线上是旧版本，用户不受影响。排查 `docker logs admin_app` 定位。

---

## 紧急回滚

### 方式 A：用 deploy.sh 指定旧 tag

```bash
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.2
```

deploy.sh 的回滚机制会在新镜像健康检查失败时自动触发。但如果**新版本能启动但业务逻辑有 bug**（健康检查过了但用户反馈有问题），就手动指定旧 tag 跑一遍 deploy.sh。

### 方式 B：DB 迁移也要回退

如果新版本引入了破坏性迁移（不常见，应避免）：

```bash
# 回退一步迁移
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    run --rm --no-deps app alembic downgrade -1

# 回退到指定版本
docker compose ... run --rm app alembic downgrade <revision_id>

# 再部署旧镜像
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.2
```

**Rule**：**破坏性迁移**（删字段、删表、改类型、改约束）部署前**必须先备份 DB**（见 [数据备份](#数据备份--恢复)）。

### 方式 C：核爆回滚（连 DB 一起回）

极端情况下用备份恢复：
```bash
# 1. 停 app / worker / scheduler
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    stop app worker scheduler

# 2. 恢复 DB 到出事前
docker exec -i admin_postgres pg_restore -U admin -d admin --clean --if-exists < /path/to/backup.dump

# 3. 部署上一版镜像（不跑 migration）
DOCKER_IMAGE=ghcr.io/youorg/admin:v1.2.2 docker compose ... up -d app worker scheduler
```

---

## 监控 / 日志

### 日志

所有容器日志走 stdout，用 `docker logs`：
```bash
docker logs -f admin_app            # 实时
docker logs --tail 100 admin_app    # 最近 100 行
docker logs --since 10m admin_app   # 最近 10 分钟
docker logs --since 2026-04-21T10:00:00 admin_app  # 指定时间点开始
```

日志格式：`structlog` 输出 JSON（生产）或彩色文本（dev）。字段：
- `level`：info / warning / error
- `event`：事件名（如 `access` / `app.startup` / `im.sse.subscribed`）
- `request_id`：追踪一个请求的完整链路
- 其他业务字段

### 按 request_id 全链路追踪

```bash
# 从响应头拿 request_id，或从 Sentry 详情找
docker logs admin_app 2>&1 | grep request_id=abc123def
```

### 指标（Prometheus）

暴露在 `/metrics`：
```bash
curl http://localhost:8030/metrics | head
```

接入 Prometheus 抓取（例子 `prometheus.yml`）：
```yaml
scrape_configs:
  - job_name: admin
    static_configs:
      - targets: ['your-server:8030']
```

### 分布式追踪（OpenTelemetry）

配 `OTEL_EXPORTER_OTLP_ENDPOINT=tempo:4317`（或 Jaeger、SigNoz），每条请求自动生成 span 链路，能在 Grafana Tempo UI 看到 "HTTP → DB → Redis" 的耗时。

### 异常（Sentry）

配 `SENTRY_DSN`，未捕获异常自动上报。面板里可以按 user / release 过滤，关联 release 是 tag 值（`v1.2.3`）。

---

## 数据备份 / 恢复

### 每日自动备份（建议）

创建 `/etc/cron.d/admin-backup`：
```
# 每天凌晨 2:30 备份 PG + 上传到 S3
30 2 * * * root /opt/admin/scripts/backup.sh
```

`scripts/backup.sh`（自行创建）：
```bash
#!/bin/bash
set -e
STAMP=$(date +%Y%m%d_%H%M%S)
DUMP=/tmp/admin_backup_${STAMP}.dump
docker exec admin_postgres pg_dump -U admin -Fc admin > "$DUMP"
aws s3 cp "$DUMP" s3://your-backup-bucket/admin/${STAMP}.dump
rm "$DUMP"
# 保留远端 30 天由 S3 lifecycle 规则管
```

### 手动备份

```bash
docker exec admin_postgres pg_dump -U admin -Fc admin > backup_$(date +%Y%m%d_%H%M%S).dump
```

### 恢复

```bash
# 停 app 防止写入冲突
docker compose -f ... --profile app stop app worker scheduler

# 恢复
docker exec -i admin_postgres pg_restore -U admin -d admin --clean --if-exists < backup.dump

# 重启
docker compose -f ... --profile app up -d app worker scheduler
```

### Redis 备份

Redis 是缓存层，丢了会让限流计数 / 缓存全失（可重建），通常不需备份。如需：

```bash
docker exec admin_redis redis-cli SAVE  # 同步 RDB 落盘
docker cp admin_redis:/data/dump.rdb ./redis_$(date +%Y%m%d).rdb
```

---

## 密钥轮换

### 什么时候需要轮换

- 怀疑 `APP_SECRET_KEY` 泄露（员工离职 / 仓库被扫 / 服务器被入侵）
- 常规例行（建议每年一次）

### 影响

- **所有现存 JWT 立即失效** → 所有已登录用户被踢下线（需重新登录）
- **所有 CSRF cookie 立即失效** → 用户刷一次页面拿新 cookie

### 步骤

```bash
# 1. 生成新 key
NEW_KEY=$(openssl rand -hex 32)

# 2. 写进 .env
sed -i.bak "s/^APP_SECRET_KEY=.*/APP_SECRET_KEY=$NEW_KEY/" /opt/admin/.env

# 3. 重启 app / worker / scheduler
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    up -d --force-recreate app worker scheduler

# 4. 通知用户重新登录（或等他们自己发现）
```

### Resend / OAuth / 其他第三方 secret

这些存在 DB 的 `notification_channels.config` 或环境变量里，按各自流程轮换后用 UI 或 `.env` 更新 + 重启。

---

## 容量规划

### 单实例承载力（参考）

- **单 uvicorn 进程**（默认）：~200 req/s（业务轻量）/ ~50 req/s（重查询）
- **单 worker 进程**：处理 Taskiq 任务 ~50 task/s
- **SSE 连接**：单进程上千条长连接 OK（epoll），再多上 gunicorn 多 worker + sticky session

### 扩容

**单机竖向扩**：
- uvicorn 换 gunicorn：Dockerfile 入口改 `gunicorn -k uvicorn.workers.UvicornWorker -w 4`
- Taskiq worker：`--workers 4` 或起多个 `admin_worker_N` 容器

**横向扩**：
- app 容器跑 N 份，Nginx upstream 负载
- PG / Redis 换托管服务（RDS / ElastiCache）
- SSE 场景注意 sticky session（WebSocket / SSE 不能随便调度）

---

## TLS / HTTPS

强烈建议上层用 Caddy 或 Nginx + Let's Encrypt 做 TLS 终止。

### Caddy 最小配置（推荐）

```
# /etc/caddy/Caddyfile
admin.yourdomain.com {
    reverse_proxy localhost:8030
}
```

Caddy 自动申请 + 续签 Let's Encrypt 证书。

### Nginx 最小配置

```nginx
# /etc/nginx/sites-available/admin
server {
    listen 443 ssl http2;
    server_name admin.yourdomain.com;
    ssl_certificate /etc/letsencrypt/live/admin.yourdomain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/admin.yourdomain.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8030;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # SSE 需要关闭 buffering + 长超时
    location /messages/stream {
        proxy_pass http://127.0.0.1:8030;
        proxy_buffering off;
        proxy_read_timeout 24h;
        proxy_set_header Connection "keep-alive";
    }
}

server {
    listen 80;
    server_name admin.yourdomain.com;
    return 301 https://$server_name$request_uri;
}
```

### 上 HTTPS 后

- `APP_ENV=production` → `HSTS` header 自动加
- cookie 标 `Secure`（见 [src/app/api/deps.py](../src/app/api/deps.py) 里 `secure=settings.is_production`）
- `SITE_URL` 改 `https://...`

---

## CI/CD 流程

### CI（[.github/workflows/ci.yml](../.github/workflows/ci.yml)）

每个 PR / push 触发，五 job 并行：
1. **lint**：`ruff check` + `ruff format --check`
2. **typecheck**：`mypy`
3. **audit**：`pip-audit`（CVE 扫描）
4. **test**：`pytest`（真实 PG + Redis service container，覆盖率阈值 60%）
5. **docker-build**：验证镜像可构建（不推送）

全绿才能合并。

### Release（[.github/workflows/release.yml](../.github/workflows/release.yml)）

打 tag `v*` 触发：
1. 登录 GHCR
2. 构建 Docker 镜像（含缓存）
3. 推镜像到 `ghcr.io/<owner>/<repo>`，多 tag：`v1.2.3` / `1.2` / `1` / `latest`
4. **不自动部署**（由 scripts/deploy.sh 手动触发；见 [日常发版](#日常发版一键部署)）

### 不内置的（场景相关，由你加）

- **自动部署**：如需 `git push --tags` → 服务器自动拉起，可在 release.yml 末尾加一个 SSH job
- **预览环境**：PR 级别的 ephemeral env（需要 K8s 或 Fly.io / Render 等平台支持）
- **蓝绿 / 金丝雀**：看具体基础设施，compose 单机场景推荐两副本 + Nginx 切换

---

## 常见故障排查

### 1. `docker compose up -d app` 报 "image not found"
→ 忘了登录 GHCR。执行 `docker login ghcr.io`。

### 2. 部署后 `/health` 502
→ app 启动挂了。`docker logs admin_app` 看报错。常见：
- `.env` 里 `APP_SECRET_KEY` 没设
- PG 密码不对
- Redis 连不上（`REDIS_HOST` 写错）

### 3. 部署后 `/admin` 302 死循环
→ 浏览器带着旧 SECRET_KEY 的 cookie。清 cookie 或换无痕模式。（已修复：login_page 会验证并清理无效 cookie）

### 4. worker 容器起来但任务没执行
→ 查 `docker logs admin_worker`。常见：
- 任务在 [src/app/tasks/__init__.py](../src/app/tasks/__init__.py) 没 import → 扫不到
- Redis 连不上

### 5. 定时任务没跑
→ 查 `docker ps` 是否有 `admin_scheduler`。没有 → `docker compose --profile app up -d scheduler`。

### 6. 邮件 / 通知没发出
→ 后台 `/admin/notification-channels`：
- 通道 `enabled` 打开了吗？
- `config` JSON 是否完整（api_key / from_addr）？
- 对应 Feature Flag `notify.<type>` 是否启用？
- 点"测试"按钮 → 看返回的错误信息

### 7. 迁移在容器里跑失败
→ `docker compose ... run --rm app alembic current` 看当前版本。对不上 head：
- `docker compose ... run --rm app alembic upgrade head` 试试
- 有冲突头：`docker compose ... run --rm app alembic heads` → `alembic merge` 合并

### 8. 磁盘满了
```bash
docker system df           # 看占用
docker image prune -a      # 清没用的镜像
docker volume ls           # 看卷
# PG 卷不能瞎删，持久数据在里面
```

### 9. 容器 OOM
→ 看 `docker stats`。PG 吃内存最多。加 memory limit 或升服务器。

### 10. GHCR 拉镜像很慢
→ 配镜像加速（阿里云容器镜像服务可做 GHCR 的缓存镜像）。

---

## 快速参考：部署命令速查

```bash
# ==== 首次部署 ====
git clone <repo> /opt/admin && cd /opt/admin
cp .env.example .env && vi .env
echo "$GH_PAT" | docker login ghcr.io -u <user> --password-stdin
export DOCKER_IMAGE=ghcr.io/youorg/admin:v1.0.0
docker compose up -d postgres redis
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    run --rm --no-deps app alembic upgrade head
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    run --rm --no-deps app python scripts/seed.py
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app \
    up -d app worker scheduler

# ==== 日常发版 ====
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.3

# ==== 查看状态 ====
docker compose ps
docker logs -f admin_app

# ==== 应急回滚 ====
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.2

# ==== 备份 DB ====
docker exec admin_postgres pg_dump -U admin -Fc admin > backup_$(date +%Y%m%d).dump

# ==== 恢复 DB ====
docker exec -i admin_postgres pg_restore -U admin -d admin --clean --if-exists < backup.dump

# ==== 停所有 ====
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app down

# ==== 彻底重置（⚠️ 丢数据）====
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app down -v
```

---

## 相关文档

- [二开指南](./development.md) — 新增模块 / 代码约定
- [架构说明](./architecture.md) — 系统设计
- [运维手册](./runbook.md) — 日常 + 应急操作速查
- [项目 README](../README.md) — 总览
