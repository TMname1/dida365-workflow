# 今日待办（滴答清单版）

> 只做一件事：把滴答里**今天到期（含逾期）**的任务，加上**带标签的未来任务**，按到期时间排开，点一下勾掉。

这是一个极简版：**没有估时、没有容量、没有排期、不写回滴答**。
勾选只是浏览器里的视觉状态，只影响你自己看着舒服；第二天自动清空。

## 它做什么

- 设置里只有两项：**清单 ID** 和 **非今日标签**。清单 ID 填 `*` 表示**全部清单**。
- 计划页分两段，都是**到期时间升序**、没有到期日的排最后：
  - **今日** = 今天到期 + 已逾期（**不看标签**），描述写「今日」或「已逾期3天」；
  - **非今日** = 未来的任务，且**只收带该标签的**，描述写「12月3日·周四·还剩2天」。
- 逾期标红、今天到期标绿；可以一直往后翻，看的是"还剩什么要做"。
- 勾选记在 `localStorage` 的 `dida365:done:<今天日期>` 里，读取时顺手清掉别的日期的键，所以**第二天打开就是全新的一天**。
- 顶部只有「刷新」一个动作：拉一次滴答最新数据再重新渲染。

## 快速开始

> 环境要求：Python 3.13+（用 [uv](https://docs.astral.sh/uv/) 管理）、Node 22.18+ / 24.12+、**pnpm**（版本由 `package.json` 的 `packageManager` 锁定；未安装可先 `corepack enable`）。

```bash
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
| 全部清单 | 勾选设置页的「读取全部清单（跨清单，跳过已归档）」，等价于 `list_id = *`；已归档（`closed`）的清单不读，想读就单独选它 |
| 非今日标签 | 任务上显示的那个 `#sched`，只填标签文字（不带 `#`），大小写不敏感。它只决定「非今日」段显示谁，今天到期/逾期的任务不看标签 |

⚠️ **`#f/...` 这种地址不是清单**。它可能是**分组（文件夹）**，也可能是**过滤器**（智能清单），滴答 Open API 对这两种对象都没有接口：`/open/v1/filter` 连路由都不存在。填进去会直接报「不是清单 ID」。

想复刻一个「跨清单的标签过滤器」，就用「全部清单 + 标签」：同步时遍历账号下所有清单，再按标签筛。代价是每次同步要请求清单数那么多次 `project/data`（26 个清单就是 26 次），几秒内能跑完。

只读一个清单时填错了列表就是空的——设置页有实时提示，同步前也会先校验清单是否存在。

## 数据在哪、怎么清除

| 文件 | 内容 |
| --- | --- |
| `data/app.db` | 任务镜像 + 两项设置 + 同步日志（SQLite，已在 `.gitignore`） |
| `data/token.json` | 滴答授权（独立文件，删库不影响它） |

| 想清什么 | 怎么做 | 影响范围 |
| --- | --- | --- |
| 只清示例任务 | `pnpm api:seed:clear` | 只删 `project_id='demo'` 的任务，设置和真实任务不动 |
| 全部重来 | 停后端 → 删 `data/app.db`（连 `-wal` / `-shm`）→ 重启 | 任务、设置、同步日志全没；**授权保留**，重新同步即可 |
| 只是配错了 | 直接改设置页，保存后刷新 | 只影响读取范围 |

数据都可以从滴答重新同步回来——除了浏览器里的勾选状态，那是本地的，删了就没了。

## 目录结构

```
pyproject.toml / .env / .venv     # Python 配置与虚拟环境，在最外层
package.json / pnpm-lock.yaml     # 前端依赖与锁文件
data/                             # 运行期数据（app.db / token.json）
src/client/                       # Vue 3 + Tailwind
  api/       # fetch 封装与类型
  stores/    # today.ts：任务列表 + localStorage 勾选
  views/     # TodayView / SettingsView
src/server/                       # FastAPI + SQLite
  app/api/       # health / settings / tasks / sync / auth
  app/dida/      # 滴答客户端、OAuth、DTO 映射
  app/services/  # reconcile（同步）、tasks_service（读）、settings_store
  scripts/       # dida_auth / seed_demo
  tests/
```

## 同步与读取规则

1. **范围**：`list_id` 是单个清单就只读它，是 `*` 就遍历全部清单（26 个清单 = 26 次 `project_data`）。**已归档的清单会被跳过**（清单对象上的 `closed: true`）；想看某个归档清单，就在设置里单独选它。
2. **留下谁**（`dto.in_scope`，同步和读取各过滤一遍）：到期日 `<= 今天` 的一律保留，不管有没有标签；其余只保留带「非今日标签」的。两处都做，是为了改了标签但还没重新同步时，页面上不会残留旧任务。
3. **消失即删除**：`project_data` 只返回未完成任务，所以本次没返回的旧任务一律视为完成/删除，直接 `deleted_at` 标记，不再单条回查；标记范围限定在本次扫描的清单内。
4. **排序**：`due_date` 升序、`NULL` 最后、同一天按优先级降序；没有到期日的任务永远垫底。

## 测试

```bash
pnpm api:test      # 26 条：同步范围（含跳过归档）+ 读取过滤/排序 + 设置 + 授权回跳 + 示例数据清理
pnpm api:lint      # ruff
pnpm test:unit     # 前端单测
pnpm build         # 类型检查 + 构建
pnpm test:e2e      # Playwright（会自动拉起 dev:client）
```

## 已知限制

- 单用户本地部署，无登录、无多用户隔离。
- 滴答没有 webhook，状态只在你点「刷新」时更新。
- 勾选不回写滴答：手机上、滴答客户端里看到的仍是未完成。
- 只看未完成任务；之后在滴答里完成的，会在下一次同步时从列表消失（历史不留）。
