# 滴答清单接入指南

从零到拿到 `data/token.json` 的完整步骤。照着填，不需要读代码。

全程约 5 分钟。**只做一次**，之后 token 会自动续期，除非你主动撤销。

---

## 0. 动手前的两个检查

### 检查一：你的滴答账号是怎么登录的

如果你用**微信**登录滴答，先去 App 里绑一个手机号或邮箱：

> 滴答清单 → 头像 → 设置 → 账号与安全 → 绑定手机号 / 邮箱

不绑的话，OAuth 能拿到 `code`，但换 token 时会报 `Invalid authorization code`，看起来像代码 bug，实际是账号侧限制。

### 检查二：确认这是国内版

本项目的 base URL 写死在国内版：

| | 地址 | 本项目的选择 |
| --- | --- | --- |
| 滴答清单（国内版） | `api.dida365.com` / `dida365.com` | ✅ 用这个 |
| TickTick（国际版） | `api.ticktick.com` / `ticktick.com` | ❌ 不兼容，需改 `app/dida/client.py` 的两个常量 |

国际版请去 `developer.ticktick.com`，然后自行改代码里的域名。本文档只讲国内版。

---

## 1. 创建应用

打开 <https://developer.dida365.com/manage>，用你的滴答账号登录，点 **New App**。

表单只有三个输入框，按下表填：

| 输入框 | 填什么 | 为什么 |
| --- | --- | --- |
| **Name** | `dida365-workflow`（随你喜欢） | 只用于在授权页和滴答的授权管理里显示。填项目名最方便日后辨认。 |
| **App Service URL** | **留空** | 这是"应用主页"，给你做的网站用的。我们跑在本机、没有公网主页，填了也没意义，而且它**不参与 OAuth 校验**，填错不影响授权。 |
| **Description** | **留空** | 纯展示。 |

填完点 **Add**。

> 如果你的表单里 Name 要求必填但 App Service URL 也标了必填（不同版本界面略有差异），就填 `http://127.0.0.1:8000`。这只是个占位，不会有人访问它。

创建成功后，列表里会出现这一行，右侧有 **Edit**。

---

## 2. 填 OAuth Redirect URL（唯一会被严格校验的字段）

点 **Edit**，找到 **OAuth Redirect URL**，粘贴：

```
http://127.0.0.1:8000/api/auth/callback
```

点 **Save**。

### 这一项为什么必须一字不差

授权成功后，滴答会把浏览器**重定向到这个地址**，并把一次性 `code` 挂在查询参数里：

```
http://127.0.0.1:8000/api/auth/callback?code=xxxxxx&state=dida
```

滴答会拿你登记的这个地址，和请求里带的 `redirect_uri` 做**逐字符比对**。任何一处不同都会直接拒绝，报 `redirect_uri mismatch`：

| 后台登记的 | 实际请求的 | 结果 |
| --- | --- | --- |
| `http://127.0.0.1:8000/api/auth/callback` | 同左 | ✅ |
| 同上 | `http://localhost:8000/api/auth/callback` | ❌ 主机名不同 |
| 同上 | `https://127.0.0.1:8000/api/auth/callback` | ❌ 协议不同 |
| 同上 | `http://127.0.0.1:8000/api/auth/callback/` | ❌ 多了个尾部斜杠 |
| 同上 | `http://127.0.0.1:5173/api/auth/callback` | ❌ 端口不同 |

### 三个容易踩的坑

1. **裸主机名会被拒。** 后台只接受 `localhost` 或完整域名，`http://myserver:8000/...` 这种保存不了。`127.0.0.1` 是 IP，一般能通过；万一被拒，就把这里和 `.env` **两边同时**改成 `http://localhost:8000/api/auth/callback`。
2. **不能带查询参数或通配符。** `?foo=1`、`*`、多个地址用逗号分隔——都不行，只能一条精确 URL。
3. **端口必须是后端实际端口。** 我们后端默认 8000。如果你改了 `dev:api` 的端口，这里和 `.env` 都要跟着改。

---

## 3. 把两个凭据填进 `.env`

还在 **Edit** 页面，复制 **Client ID** 和 **Client Secret**。

打开**仓库根目录**的 `.env`（不是 `.env.example`，没有就复制一份：`cp .env.example .env`），填成：

```ini
DIDA_CLIENT_ID=你复制到的client_id
DIDA_CLIENT_SECRET=你复制到的client_secret
DIDA_REDIRECT_URI=http://127.0.0.1:8000/api/auth/callback
```

三个值分别是什么：

| 变量 | 含义 | 能不能公开 |
| --- | --- | --- |
| `DIDA_CLIENT_ID` | 应用编号，会出现在授权链接里 | 可以，它本来就暴露在浏览器地址栏 |
| `DIDA_CLIENT_SECRET` | 应用密码，只在后端换 token 时用 | **绝对不行** |
| `DIDA_REDIRECT_URI` | 授权完成后跳回的地址 | 必须与后台登记完全一致 |

`.env` 已在 `.gitignore` 里，不会被提交。仍然建议：不要截图发人、不要粘进聊天窗口。

---

## 4. 执行授权

```bash
pnpm api:auth
```

脚本会打印一条授权链接，形如（参数值已省略，`scope` 实际会被 URL 编码成 `tasks%3Aread+tasks%3Awrite`）：

```
https://dida365.com/oauth/authorize?client_id=xxx&scope=...&state=dida&redirect_uri=...&response_type=code
```

**在浏览器打开它 → 登录（如果没登录）→ 点「同意授权」**。

然后浏览器会跳到回调地址。此时有两种情况，任选一种处理：

### 情况 A：后端没在跑（推荐，最省事）

浏览器会显示"无法访问此网站"——**这是正常的**，因为 8000 端口上没有服务。

看地址栏，它是这样的：

```
http://127.0.0.1:8000/api/auth/callback?code=AbC123&state=dida
```

**把整条 URL 复制，粘回脚本的提示符**（`2) 授权后把浏览器地址栏整条 URL 粘到这里`），回车。

脚本会自动从 URL 里抽出 `code` 去换 token。`code` 是一次性的，几十秒内有效，粘完立刻生效。

### 情况 B：后端已经在跑

如果 `pnpm dev:api` 正在运行，浏览器跳到回调地址时，我们的接口会**自动**换 token 并落盘，页面显示跳回首页。

这时脚本那边还停在等待输入——直接 `Ctrl+C` 退出即可，token 已经存好了。用这个方式验证：

```bash
curl http://127.0.0.1:8000/api/health
# 期望看到 "token_ready": true
```

### 方式 C：让脚本自己接住回调（可选）

```bash
pnpm api:auth --server --port 8765
```

脚本会在 8765 端口起一个临时服务自动收 `code`。**前提是后台登记的 redirect 也得是 8765**：

```
http://127.0.0.1:8765/api/auth/callback
```

后台和 `.env` 两处都要改。只为了收一次回调改两处，通常不如情况 A 划算。

成功时输出：

```
✓ 授权成功
   access_token: eyJhbGci… (长度 1024)
   refresh_token: 已保存
   落盘位置: D:\dida365-workflow\data\token.json
```

`refresh_token` 显示"已保存"就对了——以后 access_token 过期会自动续，不用再授权。

---

## 5. 验证是否真的通了

两步，都不需要额外脚本：

**① 后端认得这个 token：**

```bash
curl http://127.0.0.1:8000/api/health
# 期望看到 "token_ready": true
```

**② 页面真的能读到任务：**

打开前端 → **设置** → 选择清单（或勾全部清单）和标签 → 保存 → 点「立即刷新」。

- 提示「扫描 N 个清单，拉取 N 条，新增 X，更新 Y，不在范围跳过 Z」就说明链路通了。
- 若提示「请先在设置里选择要读取的清单」，说明设置没保存成功。
- 若提示滴答接口 4xx/5xx，多半是 token 失效或清单 ID 不对，重跑一次 `pnpm api:auth`。

清单 ID 的找法：在滴答里点开那个清单，网页地址里的那串 ID（形如 `6b0a6ceee4b0a18c74d63bba`）；
设置页也有「或从我的清单里选」下拉，直接挑一个更省事。
注意 `#f/...` 这种地址是**分组（文件夹）或过滤器**，不是清单——Open API 对这两种都没有接口，
填了会报「不是清单 ID」。想复刻跨清单的过滤器，就勾选「读取全部清单」再填标签。

标签就是任务上那个 `#sched` 的文字，只填不带 `#` 的部分。

### 顺带一提：专注记录要另配一个 Cookie

「专注清单」那一栏是另一条链路。官方 Open API 没有专注记录接口，写专注记录只能调网页版私有接口，需要额外的 `DIDA_WEB_TOKEN`：浏览器登录 dida365.com → 开发者工具 Application → Cookies → 复制 `t` 的值贴进 `.env`。**这不是 OAuth token**，两者互不替代；Cookie 过期后重贴一次即可。详见 <README.md> 的「专注记录」一节。

然后回到主流程：<README.md>

---

## 6. 报错对照表

| 报错 | 原因 | 怎么办 |
| --- | --- | --- |
| `redirect_uri mismatch` / 授权页报错 | 后台登记与 `.env` 不一致 | 逐字符比对协议、主机、端口、路径、尾部斜杠 |
| `Invalid authorization code` | ① code 已用过 ② 微信登录未绑手机/邮箱 ③ 粘贴时截断了 | 重新跑一次 `api:auth`；先绑手机号 |
| `invalid_client` / `401` 换 token 时 | Client Secret 复制错了（少了字符、带了空格） | 回 Edit 页重新复制，注意别带首尾空格 |
| 浏览器打不开回调页 | 正常现象（方式 A） | 直接从地址栏复制 URL 粘回脚本 |
| `NotConfigured` / 前端提示"未连接" | `.env` 没填或没重启后端 | 填好 `.env`，重启 `pnpm dev:api` |
| 同步时 `403` | 应用没有 tasks 权限 | 后台 Edit 里确认 scope 包含 `tasks:read` `tasks:write` |
| 一段时间后突然失效 | 口令被撤销 / 改了密码 / refresh 失败 | 重跑 `pnpm api:auth`，不用重新建应用 |

---

## 7. 什么时候需要回来改这个页面

| 场景 | 要改什么 |
| --- | --- |
| 后端换端口（8000 → 9000） | 后台 OAuth Redirect URL + `.env` 的 `DIDA_REDIRECT_URI` |
| 换机器 / 重装系统 | 不用改后台，`data/token.json` 拷过去即可（或重跑 `api:auth`） |
| 想撤销这个系统的权限 | 滴答网页版 → 设置 → 账号与安全 → 授权管理 → 移除；或后台删应用 |
| Client Secret 泄漏 | 后台 Edit 里重置 Secret，更新 `.env`，重跑 `api:auth` |
| 授权时报 scope 错误 | 后台确认应用勾选了任务读写权限 |

---

## 8. 安全底线（三条）

1. **`.env` 和 `data/token.json` 都不进版本库。** 两者都已在 `.gitignore`，别手动 `git add -f`。
2. **`client_secret` 只存在本机后端。** 它永远不该出现在浏览器、前端打包产物或日志里。我们的代码里它只在 `app/dida/oauth.py` 的 Basic 认证头出现一次。
3. **这个系统只申请了任务读写权限。** 它看不到你的账号设置、支付信息、其他应用授权。哪天不想用了，撤销这一个应用即可，不用改密码。
