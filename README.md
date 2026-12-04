# 待办（滴答清单版）

> 只做一件事：把滴答里**带指定标签**的未完成任务按到期时间排开，点一下勾掉。

这是一个极简版：**没有估时、没有容量、没有排期**。
勾选只是浏览器里的视觉状态，只影响你自己看着舒服；第二天自动清空。

唯一的例外是文末的「专注记录」——它会真的往滴答里写专注记录、把配成对的任务删掉，默认关闭（清单留空即不启用）。

## 它做什么

- 设置里有三项：**清单 ID**、**过滤标签**、**专注清单**。清单 ID 填 `*` 表示**全部清单**。
- 计划页只有一个列表，**到期时间升序**、没有到期日的排最后：
  - 标签留空就不过滤，清单里的未完成任务全列出来；
  - 填了标签就**只收带该标签的**，不看到期日。
  - 日期描述写「今日」「已逾期3天」或「12月3日·周四·还剩2天」。
- 逾期标红、今天到期标绿；可以一直往后翻，看的是"还剩什么要做"。
- 勾选记在 `localStorage` 的 `dida365:done:<今天日期>` 里，读取时顺手清掉别的日期的键，所以**第二天打开就是全新的一天**。
- 顶部只有「刷新」一个动作：拉一次滴答最新数据再重新渲染。

### 按任务折叠：还剩 N 天内才显示

每个任务可以单独设一个阈值，**剩余天数大于阈值就收进列表底部的折叠区**，点「展开」才出现：

- 鼠标移到任务行上，右侧出现时钟图标，点开填天数（0–365），或用 `当天 / 1天 / 3天 / 7天 / 14天 / 30天` 快捷设置；「取消折叠」恢复一直显示。
- 阈值存在服务端的 `task_pref` 表（按 task id），换设备/换浏览器都还在，同步也不会冲掉；没设过的任务一律一直显示。
- 没有到期日的任务不存在"还剩几天"，不参与折叠，也不显示时钟图标。
- 列表顶部可按 **全部 / 有日期 / 无日期** 分类筛选（选择存在 `localStorage` 的 `dida365:category`）。
- 折叠只影响展示，不影响「共 N 项」「已完成」的计数口径——它们跟着当前分类走。

### 无日期任务可以拖动排序

没有到期日的任务没有天然先后，顺序由你拖出来：

- 只有**无日期**的行能拖（按住任意位置拖，光标是抓手）；有日期的一条由到期时间定位，拖不动，拖到它上面松手也不会有反应。
- 拖动时目标行的上方/下方会出现一条薄荷色横线，松手就插到那儿；被拖的那行变淡。
- 顺序存在服务端的 `task_order` 表（按 task id，`position` 越小越靠前），换设备还在，同步也不会冲掉；只改了没保存成功会在顶部提示，刷新后以后端为准。
- **还没拖过的任务**（新同步进来的）排在无日期段的最前面，按优先级、标题排；拖过一次之后这一段就按你排的来。
- 已勾选（收进「已勾选完成」）和正在聚焦的行不参与拖动，免得拖动抢掉选中描述文字的手势。

### 聚焦单个任务

点任务行的任意空白处（标题、日期、行尾留白），这一行加薄荷色描边，**其它行淡下去**；再点它一次、或点顶部「退出聚焦 ✕」就恢复。

- 勾选圆圈、行尾图标、阈值编辑框都不会误触发聚焦；点另一行等于把聚焦换到那一行。
- 聚焦状态存在 `localStorage` 的 `dida365:focus:<今天日期>`，刷新还在，**第二天自动清**；聚焦的任务如果没了（完成/删除），刷新时会自动解除。

### 跳到滴答里编辑

行尾的 ↗ 按钮会在新标签页打开 `https://dida365.com/webapp/#p/<清单ID>/tasks/<任务ID>`，直接定位到这个任务——要改标题、日期、清单之类的，回滴答改完回来点「刷新」。

## 快速开始

> 环境要求：Python 3.13+（用 [uv](https://docs.astral.sh/uv/) 管理）、Node 22.18+ / 24.12+、**pnpm**（版本由 `package.json` 的 `packageManager` 锁定；未安装可先 `corepack enable`）。

```bash
# 0. 在仓库根目录 .env 里设登录账号（没有 .env 就先 cp .env.example .env）
#    AUTH_USERNAME / AUTH_PASSWORD

# 1. 装依赖
uv sync
pnpm install

# 2. 灌一份示例数据，先看效果（不需要滴答授权）
pnpm api:seed          # 清单 ID = demo，标签 = sched

# 3. 起服务（一条命令，或分两个终端跑 dev:client / dev:api）
pnpm dev:all
#   前端 http://localhost:5173
#   后端 http://127.0.0.1:8000

# 单端口模式：构建后由 FastAPI 直接托管
pnpm build             # 产物在 dist/，访问 http://127.0.0.1:8000
```

示例数据清掉：`pnpm api:seed:clear`；先清空再灌：`pnpm api:seed:reset`。

## 提交前检查（Git 钩子）

`pnpm install` 时 husky 的 `prepare` 会挂上两个钩子（文件在 `.husky/`）：

- **pre-commit**：用 gitleaks 扫暂存区，发现密钥 / 私钥 / JWT 就拦下本次提交。
- **commit-msg**：用 commitlint 校验提交信息，规则在 `commitlint.config.mjs`。宽松口径——`type(scope)：中文描述`，全角冒号也认，标题不限长；只卡「type 属于白名单」和「描述非空」。

gitleaks 不随 pnpm 安装，要先装：`winget install Gitleaks.Gitleaks`（或 `choco install gitleaks -y`）；装在非 PATH 位置就 `setx GITLEAKS_BIN "D:\tools\gitleaks.exe"`。**找不到 gitleaks 时提交会被直接拦下**（不让保护静默失效），提示里会给出装法。

全历史扫一遍：`pnpm secret:scan`。确认这次改动干净、要跳过钩子：`git commit --no-verify`。

## 持续集成

`.github/workflows/ci.yml` 在 **push 到 `main`**、**开 PR**、以及**手动触发**时跑四组：

| job | 跑什么 | 阻塞合并 |
| --- | --- | --- |
| `secret-scan` | gitleaks 扫**全历史**（`fetch-depth: 0`，不用 action 是为了避开组织仓库的 license） | 是 |
| `api` | `ruff check` + `ruff format --check` + `pytest` | 是 |
| `client` | `type-check` + `build` + `vitest run` | 是 |
| `e2e` | Playwright，只跑 chromium | 否，见下 |

命令一律复用 `package.json` 里的脚本，CI 里不另写一套，避免两边口径漂移。

⚠️ **仓库现在没有 git remote**（`git remote -v` 是空的），所以这个 workflow 推到 GitHub 之前不会执行。推上去之后再到仓库 Settings → Branches 把 `secret-scan` / `api` / `client` 设为必过，本地钩子才不是唯一防线。

`e2e` 为什么挂着 `continue-on-error`：`e2e/app.spec.ts` 断言的是**计划页**的内容，但加了登录守卫之后，没有登录态时 `router.beforeEach` 一定会跳 `/login`（见 `src/client/router/index.ts`），这条用例在干净环境里跑不过。两条修法：改成断言登录页，或用 Playwright 的 `storageState` 先登录再测。修好之后把 `continue-on-error: true` 删掉。

等不及 CI、想在本地一次跑完同一套检查：

```bash
pnpm secret:scan && pnpm api:lint && pnpm api:test && pnpm type-check && pnpm build && pnpm vitest run
```

## 登录（单用户）

打开任何页面都先过登录页：账号密码只认 `.env`，不入库、没有注册流程。

```bash
AUTH_USERNAME=admin
AUTH_PASSWORD=换成你自己的密码
AUTH_COOKIE_SECURE=0     # 挂在 HTTPS 反代后面时改成 1
```

- **任一留空 = 登录接口一律 503**，不是"跳过校验"（fail closed）。所以忘了配置的后果是进不去，而不是谁都能进。
- 登录态是 HttpOnly Cookie（`dida_session`，`SameSite=Lax`），前端 JS 读不到；**会话只存在后端进程内存里，重启服务就要重新登录**（改完 `.env` 重启同理）。
- 没登录时所有 `/api` 返回 `401 {code: "unauthenticated"}`，`/docs`、`/openapi.json` 也一起挡；前端路由守卫会把页面送到 `/login` 并记住原地址，登录后跳回去。
- 页面壳（`index.html`、`/assets`）不拦——否则登录页自己都加载不出来。数据全在 `/api` 后面，绕不过去。
- 同一 IP 连续错 5 次锁 60 秒（返回 `429`）。退出登录在侧栏左下角。

## 接真实的滴答清单

建应用、填表单、处理 `redirect_uri mismatch` 之类的报错，见 **[README.dida365.md](README.dida365.md)**（约 5 分钟，只做一次）。

```bash
# 1. 仓库根目录 .env 填应用凭证（https://developer.dida365.com 创建应用）
#    DIDA_CLIENT_ID / DIDA_CLIENT_SECRET / DIDA_REDIRECT_URI

# 2. 授权：浏览器同意后把整条回调 URL 粘回脚本
pnpm api:auth
```

然后回到页面 →**设置**→ 填两项 → 保存 → 点「立即刷新」（或回今日页点「刷新」）。

### 清单 ID 和标签怎么找

| 要填的 | 从哪来 |
| --- | --- |
| 清单 ID | 在滴答里点开那个清单，网页地址里的那串 ID（形如 `6b0a6ceee4b0a18c74d63bba`）。也可以直接在设置页的「或从我的清单里选」下拉里挑 |
| 全部清单 | 勾选设置页的「读取全部清单（跨清单，跳过已归档）」，等价于 `list_id = *`；已归档（`closed`）的清单不读，设置页的清单下拉里也不会列出它们 |
| 过滤标签 | 任务上显示的那个 `#sched`，只填标签文字（不带 `#`），大小写不敏感。填了只列带该标签的任务，不看到期日；留空则不过滤 |

⚠️ **`#f/...` 这种地址不是清单**。它可能是**分组（文件夹）**，也可能是**过滤器**（智能清单），滴答 Open API 对这两种对象都没有接口：`/open/v1/filter` 连路由都不存在。填进去会直接报「不是清单 ID」。

想复刻一个「跨清单的标签过滤器」，就用「全部清单 + 标签」：同步时遍历账号下所有清单，再按标签筛。代价是每次同步要请求清单数那么多次 `project/data`（26 个清单就是 26 次），几秒内能跑完。

只读一个清单时填错了列表就是空的——设置页有实时提示，同步前也会先校验清单是否存在。

## 数据在哪、怎么清除

| 文件 | 内容 |
| --- | --- |
| `data/app.db` | 任务镜像 + 任务显示阈值 + 三项设置 + 同步日志 + 专注迁移台账（SQLite，已在 `.gitignore`） |
| `data/token.json` | 滴答授权（独立文件，删库不影响它） |

| 想清什么 | 怎么做 | 影响范围 |
| --- | --- | --- |
| 只清示例任务 | `pnpm api:seed:clear` | 只删 `project_id='demo'` 的任务，设置和真实任务不动 |
| 清掉所有显示阈值 | 删 `data/app.db` 里 `task_pref` 的行 | 任务重新变回一直显示，其余不动 |
| 全部重来 | 停后端 → 删 `data/app.db`（连 `-wal` / `-shm`）→ 重启 | 任务、设置、同步日志全没；**授权保留**，重新同步即可 |
| 只是配错了 | 直接改设置页，保存后刷新 | 只影响读取范围 |

数据都可以从滴答重新同步回来——除了浏览器里的勾选状态，那是本地的，删了就没了。显示阈值存在 `task_pref` 表里（不在滴答里），删库会一起丢。

老库里的废弃表（排期/容量/工时）和 `task` 的死列用 `uv run python src/server/scripts/cleanup_legacy.py` 清理：默认 dry-run，`--apply` 会先备份到 `data/backups/`。

## 目录结构

```
pyproject.toml / .env / .venv     # Python 配置与虚拟环境，在最外层
package.json / pnpm-lock.yaml     # 前端依赖与锁文件
data/                             # 运行期数据（app.db / token.json）
src/client/                       # Vue 3 + Tailwind
  api/       # fetch 封装与类型
  stores/    # today.ts：任务列表 + localStorage 勾选 / 分类 / 聚焦 + 拖动排序
  components/ # TaskItem.vue：任务行 + 行内聚焦、定位、还剩几天设置、拖动排序
  lib/        # due.ts：剩余天数 / 是否折叠；order.ts：拖动后的次序；dida.ts：网页版任务深链接
  views/     # TodayView / SettingsView
src/server/                       # FastAPI + SQLite
  app/api/       # health / settings / tasks / sync / auth / focus
  app/dida/      # 滴答客户端（官方 Bearer）、web_client（网页版 Cookie）、OAuth、DTO
  app/services/  # reconcile（同步）、tasks_service（读）、focus（专注迁移）、scheduler、settings_store
  scripts/       # dida_auth / seed_demo / cleanup_legacy（清废弃表与死列）
  tests/
```

## 同步与读取规则

1. **范围**：`list_id` 是单个清单就只读它，是 `*` 就遍历全部清单（26 个清单 = 26 次 `project_data`）。**已归档的清单会被跳过**（清单对象上的 `closed: true`），`GET /api/lists` 也直接不返回它们，所以设置页下拉里选不到归档清单。
2. **留下谁**（`dto.in_scope`，同步和读取各过滤一遍）：只看标签、不看到期日 —— 标签留空就不过滤（清单里的未完成任务全收），填了只保留带该标签的。两处都做，是为了改了标签但还没重新同步时，页面上不会残留旧任务。
3. **消失即删除**：`project_data` 只返回未完成任务，所以本次没返回的旧任务一律视为完成/删除，直接 `deleted_at` 标记，不再单条回查；标记范围限定在本次扫描的清单内。
4. **排序**：`due_date` 升序、`NULL` 最后、同一天按优先级降序；没有到期日的排在最后，段内按拖动排序的 `position`（`task_order` 表），没拖过的按优先级、标题排在这一段最前面。

## 专注记录（可选，唯一会写回滴答的功能）

滴答官方 Open API **没有**专注记录接口，所以这一块走的是**网页版私有接口**（写 `POST /api/v2/batch/pomodoro`，删 `DELETE /api/v2/pomodoro/{id}`），用 Cookie 鉴权 —— 非官方、随时可能变。任务完成仍走官方 API。

两个必须记住的坑：

- **`status: 1` 不能省**。只传 `type` 不传 `status`，服务端照样回 `200` + `id2etag`，但记录既不进统计也不进 timeline，等于白写。所以每次写完都回读确认（`exists()`），回读不到就整组算失败、不动任务。
- **`batch/pomodoro` 的 `delete` 数组不生效**。传 id 或 `{id, etag}` 都只回空响应，记录还在；删除只能走 `DELETE /api/v2/pomodoro/{id}`。

规则：

1. 在「专注清单」里，**标题完全相同**的任务按到期时间升序两两配对：第 1&2 条一对、第 3&4 条一对，奇数条时最后一条落单。
2. 一对里时间早的当开始、晚的当结束，写一条专注记录（必须带 `status = 1`）。
3. 记录**关联「开始」那条任务**（`taskId`），`note` 放这条任务的任务描述（`content`）。任务随后会被删除，所以记录里那个 `taskId` 会指向一条**已删除**的任务 —— 记录自身存了 `title` / `projectName` 快照，列表、统计、时长都不受影响；点进详情想跳回原任务就没了（滴答回收站里能找回）。
4. 任务项的 `startTime / endTime` **等于记录自己的起止**。填成任务自己的到期时刻（起点=终点）会让 App 的详情面板按任务那一段算时长，显示成 `0m`（列表和统计用的是记录起止，所以仍是正常值）。
5. **专注记录写成功之后**才删掉两条任务；任何一步失败都不动任务。
6. 下面这些一律**原样保留**：配不上对的、`isAllDay` 全天任务、任一端时间还没到、时长 < 1 分钟或 > 12 小时。

关于 `type`：我们发 `type = 1`（正计时），但**服务端会改写成 `type = 0`（番茄）**—— 实测发 1 或 2、`added` 真或假，回读一律是 0；换 `POST /api/v2/pomodoro` 直接 500，没有别的写入端点。所以这批记录会进「今日番茄」计数，但**专注时长按两个任务的真实时间差算**，不会被取整成 25 分钟。这是私有接口的限制，不是配置问题。

每天 00:00 自动跑一轮；设置页也能「预览配对」或「立即执行」。**先预览，确认无误再执行。**

| `.env` 变量 | 说明 |
| --- | --- |
| `DIDA_WEB_TOKEN` | 浏览器 Cookie 里 `t=` 的值。只贴值，不贴整串 Cookie；过期后重贴 |
| `FOCUS_CRON_ENABLED` | `1` 开自动跑，`0` 只用设置页按钮 |
| `FOCUS_MIN_MINUTES` / `FOCUS_MAX_MINUTES` | 配对时长上下限（分钟），默认 1 / 720 |

去重与重试：每一对都记在 `focus_migration` 表里（`pending → recorded → done`），`focus_id` 本地生成并复用。所以「记录写成功、任务只删掉了一条」之后重跑只会补删除，不会重复写记录；删除接口返回 404 当作成功（本来就不在了）。

注意：调度循环依赖**单 worker**。多 worker 会各起一个循环，数据库唯一约束能兜住重复记账，但会白跑网络请求。

## 测试

```bash
pnpm api:test      # 116 条：登录门禁/限流 + 同步范围（含跳过归档）+ 读取过滤/排序/拖动排序 + 设置 + 授权回跳 + 示例数据清理 + 专注配对与迁移 + 老库结构清理
pnpm api:lint      # ruff
pnpm test:unit     # 前端单测
pnpm build         # 类型检查 + 构建
pnpm test:e2e      # Playwright（会自动拉起 dev:client）
```

CI 跑的就是上面这些（e2e 目前非阻塞，原因见「持续集成」）。

## 已知限制

- 单用户：只有一个账号（`.env` 里的 `AUTH_USERNAME` / `AUTH_PASSWORD`），没有多用户隔离和权限体系。会话在进程内存里，只支持单 worker。
- 滴答没有 webhook，状态只在你点「刷新」时更新。
- 勾选不回写滴答：手机上、滴答客户端里看到的仍是未完成。
- 只看未完成任务；之后在滴答里完成的，会在下一次同步时从列表消失（历史不留）。
