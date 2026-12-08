# syntax=docker/dockerfile:1
#
# 这个镜像**只在本地/CI 构建**，服务器只 pull 成品运行。
# 原因见 README.deploy.md 附录 A：生产机只有 2核2G，还跑着别的服务（常驻约 1.5G），
# 在上面跑一次 vite build 基本必然 OOM。
#
# 前后端分离，这个镜像**只含后端**：
#   前端静态产物 → Cloudflare Pages（`pnpm deploy:client`）
#   后端 api     → 本镜像 → 阿里云 ECS（Cloudflare Tunnel 回源 127.0.0.1:8000）
#
# 镜像里没有 dist/：main.py 的 _mount_static() 找不到目录会自动跳过，
# 所以访问 API 域名的 `/` 会 404 —— 那是预期的，该域名只服务 `/api`。
#
# 本地构建（必须指定平台，服务器是 x86）：
#   docker build --platform linux/amd64 -t dida365-app:local .
#
# 国内网络拉 PyPI 慢时：
#   docker build --platform linux/amd64 \
#     --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple -t dida365-app:local .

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

ENV PATH="/app/.venv/bin:$PATH"

# 路径自检：app/config.py 里 REPO_ROOT = parents[3]，
# 容器内 __file__ 是 /app/src/server/app/config.py → REPO_ROOT = /app，
# 所以 data 在 /app/data（compose 把 ./data 挂进来）。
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
