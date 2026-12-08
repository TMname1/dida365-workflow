# 部署手册：复用现有阿里云 ECS + Cloudflare Tunnel

日常更新跑一条命令：`pnpm deploy:serve`。首次上云要按第 1–5 节手工过一遍。

---

## 0. 结论与架构

**前后端分离，两个独立发布单元**：前端静态产物走 Cloudflare Pages，后端镜像跑在阿里云 ECS，两者不同源。

```
浏览器 ──https──> todo.example.com          Cloudflare Pages（SPA 静态产物）
       └─ XHR ─> todo-api.example.com      跨源：CORS 白名单 + SameSite=None Cookie
                        │  Cloudflare Tunnel（服务器主动出站长连接，无需入站端口）
                        ▼
              宿主机 cloudflared（systemd，已存在）
                        │
                        ├── http://127.0.0.1:3001  → 服务器上已有的其它服务（原样不动）
                        └── http://127.0.0.1:8000  → dida365 app（只有后端，镜像里没有 dist）
                                                      │ uvicorn --workers 1
                                                      └─ SQLite /app/data/app.db
```

| 发布单元 | 命令 | 产物去哪 | 是否重启容器 |
| --- | --- | --- | --- |
| 前端 | `pnpm deploy:client` | Cloudflare Pages 项目 `todo` | 否（**不重启、不掉登录**） |
| 后端 | `pnpm deploy:serve` | 阿里云 ACR → ECS `docker compose pull` | 是（内存会话丢失，需重新登录） |

跨源打通靠三件事，缺一个都表现为"密码对但一直回登录页"：
1. 前端 `credentials: 'include'`（`src/client/api/http.ts`）
2. 后端 CORS 放行前端来源 + `allow_credentials=True`。**白名单来自 `.env.prod` 的 `CORS_ORIGINS`**，
   代码里只写死本地 vite（仓库是公开的，不放真实域名）
3. 后端 Cookie `SameSite=None; Secure`（`src/server/app/api/login.py`，`AUTH_COOKIE_SECURE=1` 时自动生效）

### 为什么是这个形态

| 项目约束 | 来源 | 后果 |
| --- | --- | --- |
| 生产机只有 2核2G，且已被其它服务占用 | 已有服务常驻约 1.5G + cloudflared ~30M | **服务器上不能跑 `vite build`**（`node` 构建峰值 1G+ 必 OOM），所以镜像必须本地构建 |
| 单进程单 worker | `src/server/app/services/scheduler.py` 的 00:00:30 asyncio 循环，无分布式锁 | 禁止 `--workers N`、禁止多副本 |
| 前端跨源调用后端 | 前端在 CF Pages、后端在 ECS，域名不同 | 用 `VITE_API_BASE` 注入绝对地址，跨源必须 `credentials: 'include'` |
| 跨源登录 | 登录态是 HttpOnly Cookie | Cookie 必须 `SameSite=None`，而它依赖 `Secure` → `AUTH_COOKIE_SECURE=1` 不可省 |
| 改前端要快 | 改一行文案不该等镜像构建 | 前端独立 `deploy:client`，十几秒，不重启后端、不掉登录 |
| 未备案域名 | 阿里云 ICP 要求 | 只能走 Tunnel，不能绑 80/443 |
| 应用自带单用户登录 | `AUTH_USERNAME` / `AUTH_PASSWORD` + HttpOnly Cookie + 失败限流 | 不需要再加 Cloudflare Access（旧版本那层已去掉） |
| 数据在本地文件 | `data/app.db` + `data/token.json` | 必须 bind mount 到 `/app/data` |
| 无 Alembic 迁移 | `src/server/app/db.py` 只有 `create_all` | 改表结构要手工 `ALTER`；清遗留表/列用 `scripts/cleanup_legacy.py` |

内存账（2G 总量）：

| 进程 | 限额 | 说明 |
| --- | --- | --- |
| 其它服务（api） | 1g | 原有，不动 |
| 其它服务（PostgreSQL） | 512m | 原有，不动 |
| cloudflared | ~30m | 原有，不动 |
| **dida365 app** | **384m** | 实测 RSS 120–180M（Python + SQLite），留足余量 |
| 系统 + 余量 | ~100m | 内核 / sshd / 文件缓存，所以建议加 2G swap 兜底（见第 7 节） |

### 需要你替换的占位符

| 占位符 | 说明 |
| --- | --- |
| `todo.example.com` | 前端域名（Cloudflare Pages 自定义域） |
| `todo-api.example.com` | 后端域名（Cloudflare Tunnel 回源 `localhost:8000`） |
| `crpi-xxxxxxxxxxxx.cn-<region>.personal.cr.aliyuncs.com` | 你的 ACR 个人实例域名（控制台「实例列表 → 基本信息」） |
| `<server-ip>` / `<user>` | 服务器地址与 SSH 用户 |

> 真实域名见 `.env.production.example`、`deploy/.env.prod.example`，以及 `deploy/.env.prod` 的 `CORS_ORIGINS`，
> 换域名要同时改这三处（清单见 `temp/前后端分离-手动操作清单.md`）。
> 除 `.example` 模板外，这些 env 文件都在本地、不入库；代码里没有任何真实域名。

---

## 1. 一次性前置

### 1.1 ACR 新建一个仓库

阿里云控制台 → 容器镜像服务 → 个人实例 → 镜像仓库 → **创建镜像仓库**：

- 命名空间：沿用 `<命名空间>`
- 仓库名：`dida365-app`
- 类型：**私有**
- 地域：与 ECS 相同

> 不需要新建命名空间；已有的访问凭证密码（`ACR_PASSWORD`）和账号全名继续用。
> 个人版实例域名形如 `crpi-xxxxxxxxxxxx.cn-<region>.personal.cr.aliyuncs.com`，每个实例一个，**不是** `registry.cn-hangzhou.aliyuncs.com`。

### 1.2 Cloudflare Tunnel 加一条 hostname（只给后端）

现有 cloudflared 是面板模式装的（`cloudflared service install eyJ...`），所以改配置**零停机、不用重启 cloudflared**：

1. Zero Trust → **Networks** → **Tunnels** → 点开现有 tunnel。
2. **Public Hostname** → **Add a public hostname**：

   | 字段 | 值 |
   | --- | --- |
   | Subdomain | `todo-api` |
   | Domain | `example.com` |
   | Type | `HTTP` |
   | URL | `localhost:8000` |

3. 保存。CF 自动建 DNS CNAME 并签证书。

> **前端不走 Tunnel**：`todo.example.com` 交给 Cloudflare Pages（第 1.4 节），所以这里只加 `todo-api`。
> 这条 hostname 建好之前，前端无论怎么配都连不上后端。

> 若你的 cloudflared 是本地 `config.yml` 模式（`systemctl cat cloudflared` 里能看到 `--config`），则要在 `/etc/cloudflared/config.yml` 的兜底 `http_status:404` **之前**加一条：
>
> ```yaml
>   - hostname: todo-api.example.com
>     service: http://localhost:8000
> ```
>
> 然后 `sudo cloudflared tunnel ingress validate && sudo systemctl restart cloudflared`（其它服务会断几秒）。

### 1.3 Cloudflare Pages 建项目（一次性）

1. Workers & Pages → **Create** → **Pages** → **Upload assets**（本项目不用 Git 集成，直接在本地 `wrangler` 上传）。
2. 项目名填 **`todo`**（`package.json` 的 `deploy:client` 里写死了这个名字，改项目名要同步改脚本）。
3. 也可以直接用命令行创建（推荐，避免面板交互）：`pnpm exec wrangler pages project create todo --production-branch main`。`wrangler pages deploy` 遇到不存在的项目会走交互式询问，脚本化时容易卡住。
4. 本地首次使用 `wrangler` 需要授权一次：`pnpm exec wrangler login`。

自定义域名 `todo.example.com` **先不要绑**，等前端在 `<项目>.pages.dev` 上验证通过再绑（第 3.3 节）。

### 1.4 安全组 / 端口

**不用改。** 入方向仍然只留 SSH；`8000` 只在宿主机回环上，公网不可达。只需确认端口没被别的服务占：

```bash
ss -lntp | grep -E ':(8000|3001)\b'   # 3001 是已有服务（正常），8000 应为空
```

> 如果 8000 已被占用，改 `deploy/docker-compose.yml` 的 `ports` 与 Tunnel 的 URL，两处保持一致即可。

---

## 2. 本地准备（一次性）

### 2.1 依赖

- **Docker Desktop 已启动**（镜像在本地构建；服务器上不装 node/pnpm）
- `pnpm install` 过（部署脚本依赖 `tsx` / `ssh2`）
- 在 Git Bash / PowerShell 里都能跑

### 2.2 `scripts/.env.deploy`（部署脚本自己的配置，不进仓库）

```bash
cp scripts/.env.deploy.example scripts/.env.deploy
```

填这些：

| 变量 | 说明 |
| --- | --- |
| `ACR_REGISTRY` | ACR 个人实例域名，`crpi-` 开头 |
| `ACR_NAMESPACE` | `<命名空间>` |
| `ACR_USERNAME` | 阿里云**账号全名**（不是 AccessKey） |
| `ACR_PASSWORD` | ACR **访问凭证密码**（单独设的那个） |
| `IMAGE_NAME` | `dida365-app`（默认值，别乱改） |
| `IMAGE_TAG_PREFIX` | `v1`，实际 tag 是 `v1-<git短哈希>` |
| `SSH_HOST` / `SSH_USER` / `SSH_PORT` | 服务器登录信息 |
| `SSH_PASSWORD` / `SSH_KEY_PATH` | 认证二选一：有密码填密码；用密钥则密码留空、填私钥路径（如 `~/.ssh/id_ed25519`） |
| `REMOTE_DIR` | `/opt/dida365`（默认值） |

> `SSH_USER` 必须是 **root 或已加入 `docker` 组**的账号：脚本在服务器上直接执行 `docker`，不会加 `sudo`。
> 密码走 SSH 通道、镜像仓库密码走 `--password-stdin`，都不会出现在命令行历史里。

### 2.3 `deploy/.env` 与 `deploy/.env.prod`（服务器运行时配置，不进仓库）

```bash
cp deploy/.env.example deploy/.env
cp deploy/.env.prod.example deploy/.env.prod
```

- **`deploy/.env`**：只给 docker compose 做插值，只有 `APP_IMAGE` 一行。不用手填，脚本每次部署会自动改写成新 tag。
  **回滚就是手动改这一行**。
- **`deploy/.env.prod`**：给容器里的 FastAPI 读，必须认真填：

| 变量 | 生产值 | 注意 |
| --- | --- | --- |
| `AUTH_USERNAME` | 你的用户名 | **留空 = 登录接口 503**（fail closed，不是免登录） |
| `AUTH_PASSWORD` | 你的密码 | 同上；建议长密码 |
| `AUTH_COOKIE_SECURE` | `1` | 走 https 必须为 1，否则 Cookie 不带 Secure |
| `DIDA_CLIENT_ID` / `DIDA_CLIENT_SECRET` | 滴答开放平台凭证 | 与本地一致即可 |
| `DIDA_REDIRECT_URI` | `https://todo-api.example.com/api/auth/callback` | 必须是**后端域名**，且与滴答后台登记值**逐字符一致** |
| `FRONTEND_ORIGIN` | `https://todo.example.com` | **必须填前端域名**；留空会把授权完的浏览器留在 API 域名上 404 |
| `CORS_ORIGINS` | `https://todo.example.com` | **跨源必需**。白名单从环境变量读，代码里只放行本地 vite；漏配 = 登录和所有接口被浏览器拦掉 |
| `CORS_ORIGIN_REGEX` | `https://([\w-]+\.)*todo[\w-]*\.pages\.dev` | 放行 CF Pages 预览域名（带随机 hash）；上线稳定后可留空。**别写死 `todo\.pages\.dev`**——pages.dev 子域全局唯一，被占时 CF 会自动加后缀（项目 `todo` 实际域名可能是 `todo-a0g.pages.dev`），写死会导致预检 400 |
| `DIDA_WEB_TOKEN` | 网页版 Cookie 的 `t=` 值 | 只有「专注记录迁移」用，会过期 |
| `APP_DB_PATH` | `/app/data/app.db` | 对应 `./data` 挂载 |
| `TOKEN_FILE` | `/app/data/token.json` | 同上 |
| `APP_TZ` | `Asia/Shanghai` | **别改**，scheduler 靠它算 00:00:30 |
| `FOCUS_CRON_ENABLED` | `1` | `0` = 只保留手动按钮 |

> 这两个文件被 `.gitignore` 忽略（`.env*` 只放行 `*.example`）。**它们是唯一真相**：脚本每次部署都会整份覆盖服务器上的同名文件，所以不要在服务器上 `vi` 改配置，改了下次部署也会被冲掉。

### 2.4 先在本机确认两条链路都能构建

```bash
pnpm install
cp .env.production.example .env.production   # 首次；之后按需改里面的 API 地址
pnpm build                     # 含 vue-tsc 类型检查
pnpm build-only && node scripts/prepare-pages.mjs   # 前端产物 + 404.html 兜底
docker build --platform linux/amd64 -t dida365-app:local .
```

`.env.production` **不入库**（和 `deploy/.env.prod` 一样走"只放行 `*.example`"的规则），每台机器自己复制。

`prepare-pages.mjs` 会自检两件事，任一不满足直接退出：

1. `.env.production` 存在且 `VITE_API_BASE` 是绝对地址；
2. 构建产物里真的带上了那个域名。

这条自检是必要的：如果构建时没读到 `.env.production`，产物里的 API 基地址会回退成相对路径 `/api`，
部署到 Pages 后所有请求都打到 `todo.<域名>/api`（Pages 上没有这个路由）——
表现是**登录页能打开、但什么都点不动**，且 curl 查不出问题。

构建失败先修好再往下走，别等推到服务器才发现。

---

## 3. 首次部署

### 3.1 后端

```bash
# 1) 服务器建目录（只需一次）
ssh <user>@<server-ip> 'sudo mkdir -p /opt/dida365/data && sudo chown -R $USER:$USER /opt/dida365'

# 2) 本地一键部署（构建 → push → 上传 compose/env → 服务器 pull & up）
pnpm deploy:serve
```

脚本做的事：

1. `docker build --platform linux/amd64 -f Dockerfile -t dida365-app:local .`
2. 打 tag `<ACR>/<命名空间>/dida365-app:v1-<git短哈希>`
3. `docker login`（密码走 stdin，不进命令行历史）+ `docker push`
4. SSH 到服务器：`mkdir -p /opt/dida365` → 上传 `docker-compose.yml`、`.env.prod`、`.env`（`APP_IMAGE` 已改写为新 tag）
5. 服务器 `docker login` → `docker compose pull && docker compose up -d`
6. 清理服务器本地旧镜像（只留当前 tag；云端 ACR 历史 tag 全保留）
7. 打印 `docker compose ps`，并轮询 `http://127.0.0.1:8000/api/health`（30 秒内）

### 等价的手动命令（脚本出问题时对照用）

```bash
# 本地
ACR=crpi-xxxxxxxxxxxx.cn-<region>.personal.cr.aliyuncs.com
TAG=v1-$(git rev-parse --short HEAD)
docker build --platform linux/amd64 -t dida365-app:local .
docker tag dida365-app:local $ACR/<命名空间>/dida365-app:$TAG
echo "$ACR_PASSWORD" | docker login --username=<账号全名> --password-stdin $ACR
docker push $ACR/<命名空间>/dida365-app:$TAG

# 上传配置（deploy/.env 里的 APP_IMAGE 先改成上面的 $TAG）
scp deploy/docker-compose.yml deploy/.env deploy/.env.prod <user>@<server-ip>:/opt/dida365/
ssh <user>@<server-ip> 'chmod 600 /opt/dida365/.env /opt/dida365/.env.prod'

# 服务器
ssh <user>@<server-ip>
echo '<ACR密码>' | docker login --username=<账号全名> --password-stdin $ACR
cd /opt/dida365 && docker compose pull && docker compose up -d && docker compose ps
```

> 首次启动时 `data/` 必须是空的。**不要把本地的 `app.db` 拷上去**：空库时 `_should_catch_up()` 因为 `last is None` 不会补跑迁移；一旦库里有今天早于 00:30 的成功 `sync_log`，容器一起来就会立刻跑一轮专注记录迁移，直接改动你的滴答任务。

### 3.2 前端

后端 3.1 跑完、`curl https://todo-api.example.com/api/health` 通之后再做这一步。

```bash
# 首次需要授权一次（浏览器弹 CF 登录页）
pnpm exec wrangler login

# 确认 .env.production 存在（没有就 cp .env.production.example .env.production）
pnpm deploy:client
# = pnpm build-only && node scripts/prepare-pages.mjs
#   && wrangler pages deploy dist --project-name todo
```

输出里会给出 `https://<hash>.todo.pages.dev` 预览地址和 `https://todo.pages.dev` 生产地址。
**先在 `todo.pages.dev` 上验证**（前提：`.env.prod` 的 `CORS_ORIGIN_REGEX` 已配好并重建过容器）：

- [ ] 打开后是登录页（不是白屏）
- [ ] 输密码能进，刷新仍是登录态
- [ ] 首页任务列表有数据
- [ ] `/focus` 直接刷新不 404（`404.html` 兜底生效）

> 此时**先别试滴答授权**：`FRONTEND_ORIGIN` 已指向 `todo.example.com`，而它还没绑到 Pages，
> 授权完会 302 到一个还打不开的域名。等 3.3 绑完域名再验。

### 3.3 把 `todo.example.com` 绑到 Pages（唯一会短暂停机的动作）

`todo.example.com` 现在是一条指向 `<tunnel-id>.cfargotunnel.com` 的 CNAME（Proxied），
Pages 自定义域**不能与它共存**，顺序不能反：

```bash
# 0) 保险：先加一条 todo-old.example.com → localhost:8000 的 Tunnel hostname
#    它就是旧的"前后端一体"入口，留作回滚，验证完再删
```

1. Zero Trust → Tunnels → 现有 tunnel → 删掉 **`todo`** 那条 Public Hostname（DNS CNAME 一并消失）。
   ⚠️ 此刻旧站点立刻不可用。
2. CF → Workers & Pages → `todo` → **Custom domains** → Set up a custom domain → 填 `todo.example.com` → 激活。
   通常 1–3 分钟。旧站最长也就断这么久。
3. 用 `https://todo.example.com` 重新过一遍 3.2 的清单，**这次连滴答授权一起验**：
   「设置」→ 去授权 → 同意 → 回调落在 `todo-api.example.com` → 302 回 `todo.example.com/?auth=ok` → 点「刷新」看到 `token_ready: true`。

### 3.4 验证

```bash
# 后端直连（服务器上，不经 Cloudflare）
curl -s localhost:8000/api/health
# 期望：{"status":"ok","db":"ok","dida_configured":true,"token_ready":false,...}

# 后端公网
curl -s https://todo-api.example.com/api/health

# 跨源预检必须通（返回里要有 access-control-allow-origin: https://todo.example.com）
curl -i -X OPTIONS https://todo-api.example.com/api/me \
  -H "Origin: https://todo.example.com" \
  -H "Access-Control-Request-Method: GET"

# 前端
curl -sI https://todo.example.com | head -1
```

`/api/health` 字段：`status` 进程存活 / `db` SQLite 可读写 / `dida_configured` 是否配了 client_id+secret / `token_ready` 是否已有可用滴答 token / `version`。

> `/api/health` 在 `main.py` 的 `PUBLIC_PATHS` 里（不需要登录），容器的 `healthcheck` 和上面的 curl 都靠它。**新增公开接口必须改 `PUBLIC_PATHS`**，否则会被登录中间件拦成 401。

---

## 4. 滴答授权（三选一）

### 方案 A：改回调地址 + 标准授权（推荐，一劳永逸）

1. 滴答开发者后台 → 应用 → 把 `redirect_uri` 改成 `https://todo-api.example.com/api/auth/callback`（**必须是后端域名**，逐字符一致，无尾斜杠）。
2. 浏览器打开 `https://todo.example.com` → 用 `AUTH_USERNAME` 登录（这一步会把 `dida_session` Cookie 写在 `todo-api.example.com` 上）。
3. 进「设置」→ 点「去授权」→ 在新标签页里同意。
4. 回调落在 `todo-api.example.com/api/auth/callback`（带 Cookie）→ 302 回 `https://todo.example.com/?auth=ok`，`/api/health` 的 `token_ready` 变 `true`。

> 回调路径 `/api/auth/callback` **不在** `PUBLIC_PATHS` 里：它发生在已登录浏览器的跳转中，而 Cookie 挂在 API 域名上，所以能带上。因此必须先在前端登录再点「去授权」。
> 授权成功后 `data/token.json` 生成，之后自动刷新（到期前 60 秒；遇 401 强制刷一次）。
> ⚠️ 滴答后台只登记一个回调地址，改之前旧地址立刻失效——这一步和 3.3 的域名切换请一起做。

### 方案 B：直接搬本地的 `token.json`（最省事）

`token.json` 与 `redirect_uri` 无关，只要本地那份授权还有效就能复用：

```bash
scp /d/dida365-workflow/data/token.json <user>@<server-ip>:/opt/dida365/data/
ssh <user>@<server-ip> 'chmod 600 /opt/dida365/data/token.json && cd /opt/dida365 && docker compose restart app'
ssh <user>@<server-ip> 'curl -s localhost:8000/api/health | grep -o "\"token_ready\":[a-z]*"'
```

> **refresh_token 会轮换**：同一个 token 不能在本地和服务器同时用，否则一边刷新会把另一边顶掉。
> 搬过去之后，本地就别再启动后端跑同步/迁移。

### 方案 C：SSH 隧道本地授权（滴答后台拒绝域名时）

```bash
ssh -L 8000:127.0.0.1:8000 <user>@<server-ip>
```

保持隧道，浏览器开 `http://127.0.0.1:8000`，把 `.env.prod` 的 `DIDA_REDIRECT_URI` 临时改成 `http://127.0.0.1:8000/api/auth/callback`（滴答后台同步改），授权完再改回公网地址并 `docker compose up -d`。

> 走 http 时 `AUTH_COOKIE_SECURE` 要临时改 `0` 并 `up -d`：`=1` 会让会话 Cookie 带 `Secure`，部分浏览器在 `http://` 下直接不收，表现就是「密码对但一直回登录页」，连「去授权」都点不到。
> 授权完成记得把这两个值都改回来。

---

## 5. 验收

```bash
curl -s https://todo-api.example.com/api/health        # status ok / db ok
curl -sI https://todo.example.com/focus | head -1      # Pages 上返回 404（见下方说明）
cd /opt/dida365 && docker compose ps                    # app Up (healthy)
```

> `/focus` 返回 **404 是预期的**：Pages 上不存在该路径，由 `404.html` 兜底渲染出 SPA 外壳，
> 状态码仍是 404。纯 SPA 无 SSR，不影响使用（同架构的另一个项目也是这样）。
> 判断"深链是否可用"要看浏览器里页面能不能正常渲染，不要看 curl 状态码。

手工过一遍：

- [ ] 打开站点先到登录页，输错 5 次密码被锁 60 秒，输对能进
- [ ] 首页列出到期任务，按到期时间升序；勾选后刷新仍在，换一天自动清空
- [ ] 点任务行进入聚焦，能读到描述；再点退出
- [ ] 行内「定位到滴答」能打开 `dida365.com` 对应任务
- [ ] `/focus` 页新建任务、补同名任务、看到配对
- [ ] `/settings` 改清单/标签后首页数据跟着变
- [ ] `token_ready=true`；次日看滴答里是否生成专注记录（或 `sync_log` 有 `trigger=focus-cron`）

---

## 6. 日常更新与回滚

**先判断改了什么**，只改前端就别动后端（动后端会重建容器 → 内存会话丢失 → 得重新登录）：

```bash
# 只改了前端（src/client/**、样式、文案）—— 十几秒，不重启容器、不掉登录
pnpm deploy:client

# 改后端（src/server/**、Dockerfile、deploy/.env.prod）
git commit -am "feat: xxx"
pnpm deploy:serve

# 两边都改：先 deploy:serve 再 deploy:client（后端先就位，前端不会连到不存在的接口）
```

> `deploy:client` 即使前端没改也会产生一次新的 Pages deployment，占配额。**没改就别跑。**

回滚后端（云端 ACR 保留全部历史 tag，服务器本地只留当前那个，也能重新拉）：

```bash
ssh <user>@<server-ip>
cd /opt/dida365
sed -i 's#^APP_IMAGE=.*#APP_IMAGE=<ACR>/<命名空间>/dida365-app:v1-<旧hash>#' .env
docker compose pull && docker compose up -d
```

回滚前端（Pages 保留每次 deployment）：

```bash
pnpm exec wrangler pages deployment list --project-name todo
# 或在 CF 面板 → Workers & Pages → dida365 → Deployments → 对目标版本点 Rollback
```

> 如果回滚到**分离之前**的镜像（那个镜像里带 `dist/`、要求前后端同源），必须同时把
> `todo.example.com` 指回 Tunnel 并删掉 Pages 自定义域，否则前端在 Pages 上、后端是旧逻辑，两侧对不上。

**受影响的只有 `dida365` 这个 compose 项目**（`name: dida365`），其它 compose 项目的 `up/down/pull` 互不影响。

### 改了 env 怎么办

```bash
# 改本地 deploy/.env.prod，然后重新部署（脚本会覆盖服务器上的 .env.prod 并重建容器）
pnpm deploy:serve
```

> 不要用 `docker compose restart app`：`restart` **不会**重读 `env_file`，也不清 `get_settings()` 的 `@lru_cache`。必须 `up -d`（重建容器）。

### 改了数据库结构怎么办

本项目**没有迁移机制**，`create_all` 只建缺失的表、不会给已有表加列。

- 加列：手工 `ALTER TABLE`（先备份）。
- 清理历史遗留的表/列/设置键：用 `scripts/cleanup_legacy.py`，**顺序不能反**——先跑脚本改库，再让新代码接管：

```bash
cd /opt/dida365
docker compose pull                       # 新镜像里才带这个脚本
docker compose stop app
docker compose run --rm app python src/server/scripts/cleanup_legacy.py --apply
docker compose up -d
```

> `--apply` 会自动把库备份到 `data/backups/`。脚本幂等，跑过一次再跑什么都不做。
> 反了顺序会撞老库那 9 个 `NOT NULL` 死列，插入时报 `NOT NULL constraint failed`。

---

## 7. 运维

### 日志

```bash
cd /opt/dida365
docker compose ps
docker compose logs --tail=100 app
docker compose logs -f app                 # 实时
```

应用不写文件日志，全走 stdout，由 docker json-file driver 收集（已限制 `10m × 3`）。

### 备份

```bash
# 热备（SQLite 在线备份 API，WAL 模式下安全）
docker compose exec app python -c "
import sqlite3
src = sqlite3.connect('/app/data/app.db')
dst = sqlite3.connect('/app/data/backup.db')
src.backup(dst); dst.close(); src.close()
print('ok')
"
cp /opt/dida365/data/backup.db /root/dida365-$(date +%F).db

# 冷备（最稳，含 token.json）
docker compose stop app
tar czf /root/dida365-data-$(date +%F).tar.gz -C /opt/dida365 data
docker compose start app
```

> **别用 `cp app.db`**：WAL 模式下会拿到不一致快照（还有 `-wal` / `-shm`）。

### `DIDA_WEB_TOKEN` 过期

只影响「专注记录迁移」（走网页版私有 API 的 Cookie），OAuth 链路不受影响。表现为每日迁移报鉴权失败。

处理：浏览器登录滴答网页版 → DevTools → Application → Cookies → 复制 `t` 的值 → 改本地 `deploy/.env.prod` → `pnpm deploy:serve`（或服务器上改完 `up -d`）。

### 登录态

会话 token 只存在进程内存里（`services/sessions.py`），**每次重建容器 / 重启服务都要重新登录**。Cookie 有效期 30 天只用于「关浏览器再打开」，不代表重启后仍有效。

### 磁盘

```bash
docker system df
docker image prune -f          # 清无 tag 的悬空镜像
journalctl --disk-usage        # cloudflared 日志走 journald
```

### 2G swap（小内存保险丝）

```bash
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
sysctl vm.swappiness=10 && echo 'vm.swappiness=10' >> /etc/sysctl.conf
```

正常负载不该吃 swap；它只是防止某个峰值把已有服务一起 OOM 掉。

### 彻底卸载

```bash
cd /opt/dida365 && docker compose down
sudo rm -rf /opt/dida365
# 记得回 Cloudflare 删掉那条 Public Hostname，ACR 里可选删掉 dida365-app 仓库
```

---

## 8. 踩坑速查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `pnpm deploy:serve` 报「Docker 环境未就绪」 | Docker Desktop 没启动 | 启动 Docker Desktop，确认 `docker version` 有 Server 段 |
| 服务器 `pull` 报 `unauthorized` / `denied` | 服务器没登录 ACR，或仓库是私有且凭证错 | 脚本会自动 login；手工跑时确认 `docker login` 成功 |
| `pull` 报 `manifest unknown` | 镜像没推上去，或 tag 写错 | 本地 `docker push` 再看 ACR 控制台是否有该 tag |
| `pull` 很慢 | 跨地域 / 国内拉 ACR 慢 | 尽量让 ACR 实例与 ECS 同地域，可用 VPC 端点 |
| 容器起来就退出 | `.env.prod` 缺必填项 / 语法错 | `docker compose logs app` 看 pydantic 校验报错 |
| 容器一直 `unhealthy` | `/api/health` 被登录中间件拦成 401 | 确认镜像里 `main.py` 的 `PUBLIC_PATHS` 含 `/api/health`（本仓库已修） |
| 页面白屏、`/assets/*.js` 404 | 镜像里没有前端，域名却还指向 Tunnel | 把 `todo.example.com` 绑到 Pages，或补跑 `pnpm deploy:client` |
| 登录报 503 `auth_not_configured` | `AUTH_USERNAME` / `AUTH_PASSWORD` 没填 | 填好后 `up -d`（不是 `restart`） |
| 登录成功但刷新又回登录页 | 跨源没带上 Cookie：`credentials` 不是 `include`、CORS 缺 `allow_credentials`、或 Cookie 不是 `SameSite=None; Secure` | DevTools 看 `dida_session` 的 Domain 应是 `todo-api.<域名>`、SameSite=None、Secure；三项对照第 0 节 |
| 浏览器报 CORS 但 curl 有 ACAO 头 | Origin 不在白名单，或预检被登录中间件拦了 | `curl -X OPTIONS` 看有没有 `access-control-allow-origin`；确认 `.env.prod` 的 `CORS_ORIGINS` 含正式域名、`CORS_ORIGIN_REGEX` 覆盖 pages.dev，改完 `up -d` |
| 前端全站请求 404（登录页能开） | 构建产物里没注入 `VITE_API_BASE`，请求打到 `todo.<域名>/api`（Pages 上不存在） | `grep -o 'https://todo-api[^"]*' dist/assets/*.js` 必须有输出；重新 `pnpm deploy:client` |
| 授权后跳到打不开的地址 | `FRONTEND_ORIGIN` 留空或写错 | 必须是 `https://todo.example.com`，改完 `docker compose up -d` |
| 点「去授权」跳到 `127.0.0.1:8000` | `DIDA_REDIRECT_URI` 还是默认值 | 改公网地址，同步改滴答后台 |
| 滴答回调报 `redirect_uri` 不匹配 | 与后台登记值不一致（尾斜杠 / http vs https） | 逐字符对齐 |
| 502 Bad Gateway | 容器没起，或 Tunnel 的 URL 写错 | `docker compose ps`；确认 service 是 `http://localhost:8000` |
| 00:00 的迁移到 08:00 才跑 | 有人给容器加了 `TZ=UTC` 并改坏 `APP_TZ` | 保持 `APP_TZ=Asia/Shanghai` |
| 迁移重复执行、滴答里出现重复记录 | 用了多 worker / 多副本 | 固定 `--workers 1`，永不横向扩容 |
| 首次启动就立刻跑了一轮迁移 | 从本地拷了 `app.db`，`sync_log` 有当天早于 00:30 的成功记录 | 首次部署 `data/` 只放 `token.json`，别放 `app.db` |
| 升级后启动报 NOT NULL constraint | 模型已不写那 9 个旧列，老库里它们还是 `NOT NULL` | 先跑 `cleanup_legacy.py --apply`，再 `up -d` |
| 构建时进程被 kill（本地） | Docker Desktop 内存给太小 | Docker Desktop → Settings → Resources 调到 ≥4G |

---

## 附录 A：为什么不在服务器上 build

旧版指南是 `docker compose up -d --build`（服务器上跑 `node:24-alpine` + `vite build`）。在这台机器上这条路走不通：

- 服务器总内存 2G，已有服务的 api（≤1G）与数据库（512M）常年占着 1.5G；
- `vite build` + `pnpm install` 峰值 1G 上下，几乎必定被 OOMKiller 干掉，还顺带把已有服务拖进 swap；
- 服务器上是「源码 + 构建工具链」，每次升级都要重装 node 依赖，慢且不可复现。

所以改成：**本地构建 → ACR 存成品 → 服务器只 pull**。代价是本地必须开着 Docker Desktop，收益是服务器上零构建、升级秒级、任意 tag 可回滚。

前后端分离后这条更彻底：**前端连镜像都不打**，本地 `vite build` 出的 `dist/` 由 `wrangler` 直传 Cloudflare Pages，
服务器上既没有 node、也没有前端源码和产物。

本机架构若不是 x86（如 Apple Silicon），`--platform linux/amd64` 不能省，否则服务器 `exec format error`。

## 附录 B：本机试跑镜像（不碰服务器）

镜像里**只有后端**，没有 `dist/`，所以 `http://127.0.0.1:8000` 打不开界面，只能验接口。
要看界面就另开一个终端跑 `pnpm dev:client`，浏览器访问 `http://127.0.0.1:5173`
（vite proxy 把 `/api` 转到 8000，此时同源，不涉及 CORS）。

```bash
mkdir -p localdata
docker run --rm -p 127.0.0.1:8000:8000 \
  --env-file deploy/.env.prod \
  -e AUTH_COOKIE_SECURE=0 \
  -e DIDA_REDIRECT_URI=http://127.0.0.1:8000/api/auth/callback \
  -e FRONTEND_ORIGIN= \
  -v "$(pwd)/localdata:/app/data" \
  dida365-app:local

# 验证后端
curl -s http://127.0.0.1:8000/api/health
```

> `AUTH_COOKIE_SECURE=0` 时 Cookie 会自动降级成 `SameSite=Lax`（见 `login.py`），
> 否则 `SameSite=None` 缺 `Secure` 会被浏览器直接丢弃。
> `FRONTEND_ORIGIN` 这里留空：同源模式下授权完回跳自身。`localdata/` 是干净库，不会带本地 `data/app.db`。

## 附录 C：和旧版指南的差异

| 旧做法 | 现在 | 原因 |
| --- | --- | --- |
| 服务器上 `docker compose up -d --build` | 本地 build + ACR + 服务器 pull | 2G 内存构建必 OOM |
| 源码 `git clone` / `rsync` 到 `/opt/dida365` | 服务器上只有 `docker-compose.yml` + 两个 env | 服务器不编译、不碰源码 |
| Cloudflare Access 邮箱 OTP | **去掉**，只靠应用登录 | 应用已有 `AUTH_*` 登录 + 限流；Access 还会拦掉 OAuth 回调，需要额外 Bypass 规则 |
| 声称「应用无任何登录鉴权」 | 单用户登录（`.env` 的 `AUTH_*`） | 代码早已加上，旧文档过期 |
| 健康检查打 `/api/health` 但该路径要登录 | 已把 `/api/health` 加入 `PUBLIC_PATHS` | 否则容器永远 unhealthy |
| 改 env 用 `docker compose restart` | 必须 `up -d`（重建容器） | `restart` 不重读 `env_file`，`get_settings()` 还有 `lru_cache` |
