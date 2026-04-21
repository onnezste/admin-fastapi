#!/usr/bin/env bash
# 一键部署：拉镜像 → 迁移 → 滚动重启 → 健康自检 → 失败回滚。
#
# 服务器前置准备（只需一次）：
#   1. 装 Docker + Docker Compose v2
#   2. 克隆 / 上传本仓库到 /opt/admin（或你喜欢的路径）
#   3. 写 /opt/admin/.env（复制 .env.example 并填真实值；APP_SECRET_KEY 必换）
#   4. 登录 GHCR：echo "$GH_PAT" | docker login ghcr.io -u <你的用户名> --password-stdin
#      （镜像是 private 才需要；public 镜像可跳过）
#
# 日常部署：
#   cd /opt/admin
#   DOCKER_IMAGE=ghcr.io/<owner>/<repo>:v1.2.3 ./scripts/deploy.sh
# 或不指定 tag 取 latest：
#   DOCKER_IMAGE=ghcr.io/<owner>/<repo>:latest ./scripts/deploy.sh

set -euo pipefail

# ---- 参数 ----
: "${DOCKER_IMAGE:?请设置 DOCKER_IMAGE 环境变量，如 ghcr.io/owner/repo:v1.2.3}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${APP_PORT:-8030}/health}"
HEALTH_RETRIES="${HEALTH_RETRIES:-20}"
HEALTH_INTERVAL="${HEALTH_INTERVAL:-3}"

export DOCKER_IMAGE

COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile app)

say() { printf "\033[36m==>\033[0m %s\n" "$*"; }
fail() { printf "\033[31m✗\033[0m %s\n" "$*" >&2; exit 1; }

# ---- 保存当前镜像作为回滚点 ----
PREV_IMAGE="$(docker inspect --format='{{.Config.Image}}' admin_app 2>/dev/null || true)"
if [[ -n "$PREV_IMAGE" ]]; then
    say "回滚点: $PREV_IMAGE"
fi

say "目标镜像: $DOCKER_IMAGE"

# ---- 拉镜像 ----
say "拉取镜像…"
docker pull "$DOCKER_IMAGE" || fail "镜像拉取失败，检查镜像名 / GHCR 登录态"

# ---- 先确保 pg / redis 在跑 ----
say "确保 postgres + redis 就绪…"
"${COMPOSE[@]}" up -d postgres redis

# ---- 跑迁移（用新镜像一次性容器）----
say "执行 Alembic 迁移…"
"${COMPOSE[@]}" run --rm --no-deps app alembic upgrade head \
    || fail "数据库迁移失败；服务未重启，现网不受影响"

# ---- 滚动重启应用 / 后台进程 ----
say "滚动重启 app / worker / scheduler…"
"${COMPOSE[@]}" up -d --force-recreate --no-deps app worker scheduler

# ---- 健康自检 ----
say "等待 $HEALTH_URL 健康 ($HEALTH_RETRIES × ${HEALTH_INTERVAL}s)…"
for i in $(seq 1 "$HEALTH_RETRIES"); do
    if curl -fsS "$HEALTH_URL" > /dev/null 2>&1; then
        say "健康检查通过 (尝试 $i)"
        say "✅ 部署成功：$DOCKER_IMAGE"
        exit 0
    fi
    sleep "$HEALTH_INTERVAL"
done

# ---- 失败：回滚 ----
printf "\033[31m✗\033[0m 健康检查未通过，开始回滚…\n" >&2
if [[ -z "$PREV_IMAGE" || "$PREV_IMAGE" == "$DOCKER_IMAGE" ]]; then
    fail "无可回滚的前版本镜像；请手工排查（docker logs admin_app）"
fi
DOCKER_IMAGE="$PREV_IMAGE" "${COMPOSE[@]}" up -d --force-recreate --no-deps app worker scheduler
fail "回滚到 $PREV_IMAGE 完成；请排查新版本问题"
