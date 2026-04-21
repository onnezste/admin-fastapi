# 多阶段构建：builder 用 uv 快速装依赖；runtime 仅带必需文件 + 非 root 运行。
# 镜像大小与构建速度优先，tailwind/node 不进镜像（CSS 预构建产物随源码一起复制）。

# ============================================================
# Stage 1: builder —— 只解依赖到 /app/.venv
# ============================================================
FROM python:3.13-slim AS builder

# uv 是快速的 Python 包管理器
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# 先装依赖：pyproject + lockfile 变化时才重跑
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ============================================================
# Stage 2: runtime —— 生产镜像
# ============================================================
FROM python:3.13-slim

# 最小运行时依赖：libpq 不需要（asyncpg 自带）；curl 用于健康检查
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 --shell /bin/bash admin

WORKDIR /app

# 从 builder 拷 venv（已装好所有依赖）
COPY --from=builder --chown=admin:admin /app/.venv /app/.venv

# 业务文件
COPY --chown=admin:admin src/ ./src/
COPY --chown=admin:admin alembic/ ./alembic/
COPY --chown=admin:admin alembic.ini ./
COPY --chown=admin:admin scripts/ ./scripts/
COPY --chown=admin:admin static/ ./static/
COPY --chown=admin:admin templates/ ./templates/
COPY --chown=admin:admin locales/ ./locales/
COPY --chown=admin:admin pyproject.toml uv.lock ./

# 预建 uploads 目录：非 root 启动时无法在 /app 根目录 mkdir
RUN mkdir -p /app/uploads && chown -R admin:admin /app/uploads

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/src" \
    PYTHONUNBUFFERED=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=8030

USER admin
EXPOSE 8030

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8030/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8030"]
