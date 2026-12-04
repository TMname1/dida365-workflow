# syntax=docker/dockerfile:1
#
# 这个镜像**只在本地/CI 构建**，服务器只 pull 成品运行。
# 原因见 README.deploy.md 附录 A：生产机是 2核2G，还跑着 earthworm（api 1G + pg 512M），
# 在上面跑一次 vite build 基本必然 OOM。
#
# 本地构建（必须指定平台，服务器是 x86）：
#   docker build --platform linux/amd64 -t dida365-app:local .
#
# 国内网络拉 PyPI 慢时：
#   docker build --platform linux/amd64 \
#     --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple -t dida365-app:local .

# ============================================================
# 阶段一：构建前端（产物 dist/）
# ============================================================
FROM node:24-alpine AS web
WORKDIR /web
RUN corepack enable
# corepack 要按 packageManager 字段下载指定版本 pnpm；没有 TTY 时的交互确认会直接卡住构建
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
# package.json 有 "prepare": "husky"，而构建上下文里没有 .git，husky 会报错中断 pnpm install
ENV HUSKY=0

# 先只拷依赖清单，改了源码不用重装依赖（层缓存）
# pnpm-workspace.yaml 必须一起拷：pnpm 11+ 的 allowBuilds 审批表在这个文件里，
# 容器内读不到就会因未审批的构建脚本直接失败（ERR_PNPM_IGNORED_BUILDS）
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
# corepack 会按 package.json 的 packageManager 字段装上锁定版本的 pnpm
RUN pnpm install --frozen-lockfile

COPY index.html vite.config.ts tsconfig.json tsconfig.app.json tsconfig.node.json tsconfig.vitest.json env.d.ts ./
COPY public ./public
COPY src/client ./src/client

# build-only = vite build，跳过 vue-tsc 类型检查（省内存、省时间；类型检查放本地/CI）
RUN pnpm build-only

# ============================================================
# 阶段二：运行时（Python + 上面构建出来的 dist）
# ============================================================
FROM python:3.13-slim
WORKDIR /app

ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PIP_INDEX_URL=$PIP_INDEX_URL \
    UV_DEFAULT_INDEX=$PIP_INDEX_URL \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# 用 pip 装 uv（而不是 COPY ghcr.io/astral-sh/uv 镜像）：国内拉 ghcr 经常不通
RUN pip install --no-cache-dir uv

# 依赖先装，改源码不动这层
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src/server ./src/server
COPY --from=web /web/dist ./dist

ENV PATH="/app/.venv/bin:$PATH"

# 路径自检：app/config.py 里 REPO_ROOT = parents[3]，
# 容器内 __file__ 是 /app/src/server/app/config.py → REPO_ROOT = /app，
# 所以 dist 在 /app/dist、data 在 /app/data（compose 把 ./data 挂进来）。
EXPOSE 8000

# --host 0.0.0.0        容器内必须这样，否则 compose 的端口映射进不来（对外由 compose 收口到 127.0.0.1）
# --workers 1           scheduler 是进程内 asyncio 循环，多 worker 会各跑一遍专注迁移
# --proxy-headers       cloudflared 在宿主机把真实客户端 IP 写进 X-Forwarded-For；不解析的话
#                       request.client.host 永远是 127.0.0.1，登录失败限流会把所有人当成同一个 IP
CMD ["uvicorn", "app.main:app", \
     "--app-dir", "src/server", \
     "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", \
     "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"]
