# 常用开发命令；一个 target 只做一件事，PHONY 全部声明避免同名文件干扰。
# 目标命名统一：动词开头 + 宾语；例如 db-migrate / css-build。

SHELL := /bin/bash
.DEFAULT_GOAL := help

# ---- 帮助 ----
.PHONY: help
help:  ## 显示本文档里的所有命令
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z_-]+:.*##/ \
		{ printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

# ---- 安装 / 环境 ----
.PHONY: install
install:  ## 安装开发依赖（uv sync --extra dev）
	uv sync --extra dev
	uv run pre-commit install

.PHONY: up
up:  ## 启动 postgres + redis（开发模式，应用在宿主机跑）
	docker compose up -d postgres redis

.PHONY: up-app
up-app:  ## 启动完整栈（含 app 容器）
	docker compose --profile app up -d --build app

.PHONY: down
down:  ## 停止并移除所有容器
	docker compose --profile app down

# ---- 数据库 ----
.PHONY: db-migrate
db-migrate:  ## 应用所有 alembic 迁移
	uv run alembic upgrade head

.PHONY: db-revision
db-revision:  ## 生成新迁移（交互式，使用：make db-revision MSG="add xxx"）
	uv run alembic revision --autogenerate -m "$(MSG)"

.PHONY: db-downgrade
db-downgrade:  ## 回退一步迁移
	uv run alembic downgrade -1

.PHONY: seed
seed:  ## 灌入标准种子数据（幂等）
	uv run python scripts/seed.py

.PHONY: seed-demo
seed-demo:  ## ⚠️  演示数据（Faker 造 users/members/notices/audit；勿上生产）
	uv run python scripts/seed_demo.py

.PHONY: db-reset
db-reset:  ## ⚠️  清空业务表 + 重迁移 + 重 seed（保留 schema 框架）
	@echo "⚠️  将清空所有业务表数据..."
	@docker exec admin_postgres psql -U admin -d admin -c "\
		TRUNCATE TABLE user_roles, role_menus, casbin_rule, audit_logs, members RESTART IDENTITY CASCADE; \
		TRUNCATE TABLE menus, roles, dict_items, dict_types, configs, notices, positions, levels, depts, member_levels RESTART IDENTITY CASCADE; \
		TRUNCATE TABLE users RESTART IDENTITY CASCADE;"
	$(MAKE) seed

# ---- 运行 ----
.PHONY: dev
dev:  ## 本地热重载启动 uvicorn
	uv run uvicorn app.main:app --host 0.0.0.0 --port 8030 --reload

.PHONY: worker
worker:  ## 本地启动 Taskiq worker（消费异步任务）
	uv run taskiq worker app.tasks:broker --workers 1

.PHONY: scheduler
scheduler:  ## 本地启动 Taskiq scheduler（发布 cron 调度；需要 worker 消费）
	uv run taskiq scheduler app.tasks:scheduler

# ---- 发布 / 部署 ----
.PHONY: release
release:  ## 打 tag 触发 CI 推 GHCR（用法：make release V=v1.2.3）
	@test -n "$(V)" || (echo "用法: make release V=v1.2.3" && exit 1)
	git tag -a $(V) -m "release $(V)"
	git push origin $(V)
	@echo "✅ 已推 tag $(V)，CI 会构建并推到 GHCR。部署用 scripts/deploy.sh"

.PHONY: deploy
deploy:  ## 拉最新镜像 + 迁移 + 重启 + 健康自检（服务器上用；用法：make deploy IMAGE=ghcr.io/owner/repo:v1.2.3）
	@test -n "$(IMAGE)" || (echo "用法: make deploy IMAGE=ghcr.io/owner/repo:v1.2.3" && exit 1)
	DOCKER_IMAGE=$(IMAGE) ./scripts/deploy.sh

.PHONY: shell
shell:  ## 进入 Python REPL（已预先装好 app 包）
	uv run python

# ---- 前端资产 ----
.PHONY: css-build
css-build:  ## 构建 Tailwind CSS（压缩产物）
	./bin/tailwindcss -i static/src/admin.css -o static/dist/admin.css --minify

.PHONY: css-watch
css-watch:  ## Tailwind watch 模式（改模板自动重建）
	./bin/tailwindcss -i static/src/admin.css -o static/dist/admin.css --watch

# ---- 质量门 ----
.PHONY: lint
lint:  ## ruff check
	uv run ruff check src tests

.PHONY: fmt
fmt:  ## ruff format
	uv run ruff format src tests

.PHONY: type
type:  ## mypy
	uv run mypy src

.PHONY: test
test:  ## pytest 全量
	uv run pytest

.PHONY: test-quick
test-quick:  ## pytest 快速跑（无覆盖率）
	uv run pytest --no-cov -q

.PHONY: check
check: lint type test  ## lint + type + test 一把梭（CI 等价）

.PHONY: audit
audit:  ## 依赖 CVE 扫描
	uv run pip-audit

# ---- 清理 ----
.PHONY: clean
clean:  ## 删除 __pycache__ / .pytest_cache / htmlcov
	find . -type d \( -name __pycache__ -o -name .pytest_cache -o -name .mypy_cache -o -name .ruff_cache -o -name htmlcov \) -exec rm -rf {} + 2>/dev/null || true
	rm -f .coverage
