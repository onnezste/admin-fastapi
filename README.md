# Admin FastAPI Template

生产级 FastAPI + SSR 管理后台脚手架。面向**内部管理后台 + C 端会员门户**的双前台场景，一套代码两个入口。

## 技术栈

| 层 | 选型 |
|---|---|
| 框架 | FastAPI 0.130+ · Python 3.13 · SQLModel · SQLAlchemy 2.x async |
| 数据 | PostgreSQL 16 · Redis 7.4 · Alembic |
| 前端 | Jinja2 SSR · Tailwind CSS v4 · HTMX 2 · Alpine.js 3 · ECharts 5 |
| 鉴权 | JWT (HttpOnly Cookie) · Casbin RBAC · argon2id |
| 工具链 | uv · ruff · mypy · pytest · pre-commit |
| 可观测 | structlog · Prometheus · Sentry |
| 部署 | 多阶段 Dockerfile · docker-compose · GitHub Actions CI |

## 目录结构

```
src/app/
├── api/v1/               # JSON REST API
├── core/                 # 基础设施：config / db / redis / security / logging / i18n
├── middleware/           # access_log 等全局中间件
├── models/               # SQLModel 表映射
├── schemas/              # Pydantic 请求 / 响应模型
├── repositories/         # 数据访问层（查询封装）
├── services/             # 业务编排层（事务 / 异常 / 审计）
├── rbac/                 # Casbin 适配器 + 策略同步
└── portals/
    ├── admin/            # 后台 SSR（/admin/*，JWT + RBAC）
    └── client/           # C 端 SSR（根路径，会员 JWT + scope 隔离）
```

每个 portal 独立 `deps.py` / `views/` / `templates.py`；业务层（services / repositories / models）两个 portal 共享。

## 快速启动

### 前置

- Python 3.13+
- Docker + Docker Compose
- [uv](https://docs.astral.sh/uv/)（Python 包管理）

### 一次性初始化

```bash
# 装依赖 + pre-commit
make install

# 起 postgres + redis
make up

# 建 schema + 灌种子数据
make db-migrate
make seed

# 构建 Tailwind CSS
make css-build
```

### 日常开发

```bash
# 宿主机跑 uvicorn（热重载）
make dev

# 另一终端：Tailwind 监听模式
make css-watch

# 跑测试
make test-quick

# 质量门（提交前）
make check
```

访问：

- 管理后台：<http://localhost:8030/admin/login>（默认 `admin` / `admin123`）
- C 端门户：<http://localhost:8030/>
- API 文档：<http://localhost:8030/docs>
- 健康检查：<http://localhost:8030/health>
- 指标：<http://localhost:8030/metrics>

### 容器化部署

```bash
make up-app   # 构建镜像 + 启动完整栈
```

## 常用命令

```
$ make help
  install            安装开发依赖（uv sync --extra dev）
  up                 启动 postgres + redis（开发模式）
  up-app             启动完整栈（含 app 容器）
  down               停止并移除所有容器
  db-migrate         应用所有 alembic 迁移
  db-revision        生成新迁移（MSG="xxx"）
  db-downgrade       回退一步迁移
  seed               灌入标准种子数据（幂等）
  db-reset           ⚠️  清空业务表 + 重 seed
  dev                本地热重载启动 uvicorn
  css-build          构建 Tailwind CSS（压缩）
  css-watch          Tailwind watch 模式
  lint / fmt / type  代码质量三件套
  test / test-quick  测试
  check              lint + type + test（CI 等价）
  audit              依赖 CVE 扫描（pip-audit）
  clean              删除缓存目录
```

## 已内置能力

### 鉴权 & 权限
- JWT access + refresh，HttpOnly Cookie 承载；refresh rotation
- Casbin 策略引擎 + `casbin_rule` 表适配器；`rebuild_policies_from_db` 同步
- 超管 `superadmin` 通配；业务角色按菜单 code 授权
- 后台用户与 C 端会员完全隔离：独立表、独立 Cookie、Token 带 `scope` 区分

### 业务基石
- RBAC 四件套：用户 / 角色 / 菜单 / 授权
- 组织架构：部门（树）/ 岗位 / 职级
- 基础数据：数据字典 / 系统配置 / 公告
- C 端：会员 / 等级 / 注册 / 登录 / 自助改资料 / 改密
- 限流（Redis INCR + EXPIRE）+ 审计日志（独立 commit，不随业务回滚）
- 文件上传（MIME 白名单 + UUID 改名）

### 前端
- 双主题（亮 / 暗，class-based，Cookie 持久化）
- 双语（中 / 英 i18n，`locales/*.json`）
- HTMX 局部刷新（列表 / 删除示例）
- Alpine.js 轻交互 + ECharts 可视化
- Lucide 图标

### 质量 & 部署
- Ruff（lint + format）+ mypy（strict）+ pytest（覆盖率 + 分支）
- pre-commit 本地门禁
- GitHub Actions：lint / type / test（含 PG + Redis service） / docker build 并行
- 多阶段 Dockerfile（68 MB，uid=1000 非 root）
- OpenTelemetry-ready（已接 Prometheus + Sentry SDK）

### 种子数据
- 超管账号、3 个业务角色（admin / operator / viewer）
- 14 个菜单节点、6 部门、7 岗位、9 职级
- 4 类字典 + 11 条目、12 项系统配置、5 档会员等级
- 1 条欢迎公告

## 环境变量

复制 `.env.example` 到 `.env`，关键变量：

```
APP_SECRET_KEY=<openssl rand -hex 32>
APP_ENV=development|staging|production
POSTGRES_HOST / PORT / DB / USER / PASSWORD
REDIS_HOST / PORT
SENTRY_DSN=<optional>
```

## 开发约定

### 铁律
- 所有 model 字段**必须有中文 description**
- 函数 / 类 / 复杂逻辑写**中文 docstring**
- 不留注释掉的旧代码；删除就删干净
- 每次提交 `make check` 必须全绿
- 新增字段 / 表必须有 Alembic 迁移

### 提交粒度
- 一个 commit 只做一件事
- 中英文均可，动词开头；主题 ≤ 72 字符
- Body 解释"为什么"，不是"做了什么"（diff 自己会说）

### 模块交付清单
新增业务模块必须齐备：
- `models/<x>.py`（SQLModel 表）
- `schemas/<x>.py`（Pydantic 入参 / 出参）
- `repositories/<x>.py` + `services/<x>.py`
- `api/v1/endpoints/<x>.py`（JSON API）
- `portals/admin/views/<x>.py` + `templates/admin/<x>/`（SSR）
- `tests/integration/test_<x>.py`
- Alembic 迁移
- 更新 `scripts/seed.py`（如需）

## 文档导航

| 文档 | 面向 | 内容 |
|---|---|---|
| [docs/development.md](docs/development.md) | 二次开发者 / AI agent | 分层职责 · 端到端 walkthrough · 权限接入 · 模板 macro · 测试 · 任务 · 通知 · 站内信 · 陷阱 |
| [docs/architecture.md](docs/architecture.md) | 想理解系统设计的人 | 整体拓扑 · 请求生命周期 · 鉴权与 RBAC · 双 portal · 缓存 · 任务 · SSE · 关键抉择 |
| [docs/deployment.md](docs/deployment.md) | 运维 / DevOps | 环境变量清单 · 服务器前置 · 首次部署 · 一键发版 · 回滚 · 备份 · 密钥轮换 · TLS |
| [docs/runbook.md](docs/runbook.md) | 值班 / 应急 | 账号 / RBAC / 缓存 / DB / 通知 / 日志 / 部署 · 场景化操作速查 |

**新手建议阅读顺序**：README → architecture.md → development.md。

**AI agent 建议**：阅读完以上三份即可独立完成"新增业务模块 / 部署上线 / 应急处置"的常规任务。

## 发版 / 部署一览

```bash
# 开发方：打 tag 触发 CI 推 GHCR
make release V=v1.2.3

# 服务器侧：一键部署（自动：拉镜像 → 迁移 → 重启 → 健康自检 → 失败回滚）
make deploy IMAGE=ghcr.io/youorg/admin:v1.2.3
```

完整流程见 [docs/deployment.md](docs/deployment.md)。

## 许可

MIT
