# 动态每日任务调度器

> 只解决一个问题：**我有一堆任务和 deadline，每天可用时间不同，今天到底做什么、做多久。**

滴答清单负责"记任务、手机勾选、提醒"；这个系统负责"估时、算容量、排期、记账"。

## 快速开始

> 环境要求：Python 3.13+（用 [uv](https://docs.astral.sh/uv/) 管理）、Node 22.18+ / 24.12+、**pnpm**（前端包管理器，版本由 `package.json` 的 `packageManager` 锁定；未安装可先 `corepack enable`）。

```bash
# 1. 装依赖
uv sync
pnpm install

# 2. 灌一份示例数据，先看效果（不需要滴答授权）
pnpm api:seed       # 灌示例；清除示例：pnpm api:seed:clear

# 3. 起服务（两个终端，或者一条 pnpm dev:all）
pnpm dev:api      # 后端 http://127.0.0.1:8000
pnpm dev:client   # 前端 http://localhost:5173

# 单端口模式（构建后由 FastAPI 托管）
pnpm build       # 产物在 dist/，重启后端即可访问 http://127.0.0.1:8000
```

## 接滴答清单

> 建应用、填每个输入框、处理各种报错，见 **[README.dida365.md](README.dida365.md)**（图文步骤，约 5 分钟，只做一次）。

```bash
# 1. 仓库根目录 .env 填应用凭证（https://developer.dida365.com 创建应用）
#    DIDA_CLIENT_ID / DIDA_CLIENT_SECRET
#    DIDA_REDIRECT_URI 必须与后台登记完全一致

# 2. 授权（浏览器同意后把整条回调 URL 粘回脚本）
pnpm api:auth

# 3. 探针：确认官方 API 能否读写 progress（0-100 完成度）
pnpm api:probe
```

探针会打印结论并写入 `settings.progress_mode`：

| 模式 | 含义 | 进度来源 |
| --- | --- | --- |
| `progress_rw` | 官方 API 可读可写 progress | 你在 App 拖进度条，系统直接换算剩余工时 |
| `progress_ro` | 只能读 | 同上，但不回写 |
| `no_progress` | 读不到 | 计划项勾选累计 + 检查事项比例 |

## 数据在哪、怎么清除

所有业务数据只在一个文件里：`data/app.db`（SQLite，已在 `.gitignore`）。**它会一直留着**，不会自动过期，也不会被重新播种覆盖——除非你主动清。

三层清法，按需要选：

| 想清什么 | 怎么做 | 影响范围 |
| --- | --- | --- |
| 只清示例数据 | `pnpm api:seed:clear` | 只删 `project_id='demo'` 的 5 个任务 + 它们的计划项/工时 + 标了 `demo` 的当日容量。**设置、真实任务不动** |
| 全部清空重来 | 停后端 → 删 `data/app.db`（连同 `-wal` / `-shm`）→ 重启 | 任务、计划、工时、每日容量、设置全没；`data/token.json` 是另一个文件，**授权状态保留** |
| 只清计划不删任务 | 页面点「重排今天」（只重算今天、不动未来）；或 `POST /api/plan/regenerate` 全量重算 | 旧方案标记为 `superseded`，`plan` 表按 version 累积，历史可回溯 |

示例任务的 id 固定为 `demo-weekly` / `demo-material` / `demo-reading` / `demo-report` / `demo-photos`，`project_id` 是 `demo`；滴答真实任务的 id 是 24 位十六进制，两者不会撞。

三个脚本别搞混：`pnpm api:seed` 只写入/更新示例（不动真实任务）；`pnpm api:seed:clear` 只删示例；`pnpm api:seed:reset` 会**先清空全部**任务/计划/工时再灌示例，真实数据一起没，只在纯演示环境用。

## 目录结构

```
pyproject.toml / .env / .venv     # Python 配置与虚拟环境，在最外层
package.json / pnpm-lock.yaml     # 前端依赖与锁文件
data/                             # 运行期数据（app.db / token.json / probe 报告）
src/client/                       # Vue 3 + Tailwind
  api/  stores/  views/  components/
src/server/                       # FastAPI + SQLite
  app/api/                        # REST 路由
  app/dida/                       # 滴答客户端、OAuth、DTO 映射
  app/services/scheduler/         # 纯函数调度器（零 IO、零时钟）
  app/services/                   # 对账、结算、计划、写回
  scripts/                        # dida_auth / probe_dida / seed_demo
  tests/
```

## 调度规则（都在 `app/services/scheduler/`）

1. **剩余工时归一化**：`spent = max(勾选累计, 进度推算)`，不相加——天然防重复计费。
2. **先判可行性**：每个 deadline 前比较"累计剩余"与"累计容量"，排不下就明确告警"缺 X 小时，建议每天加 Y 或顺延这 2 个任务"，而不是悄悄排满。
3. **80% 是上限不是配额**：活少就排少；但截止前容量不够、或今天到期时允许吃满 100%，否则必然误判延期。
4. **30 分钟栅格 + 切片约束**：最小切片 30 分钟、单任务单日上限 3 小时（截止日当天不受限）、从今天起连续填充。
5. **稳定性三道闸**：结果没变就复用旧版；已发布/已锁定/已完成/进行中的项**逐项**冻结（勾一项不会让整天都动不了）；大范围挪动触发保护。急事要改造今天，得你手动点「重排今天」，且不动未来。
6. **每项都有理由**：`12/05 截止 · 剩余 6h · 松弛 2 天，按 80% 容量推进`。算不准可以，说不清不行。
7. **徽章只陈述事实**：`已发布`（`dida_task_id` 非空）、`已锁定`、`进行中`、`已完成`、`今日不重排`，都由后端按字段算出后随项返回，前端不从 `origin` 反推原因。

## 每日闭环

```
打开页面（懒惰重算，无需后台定时）
  → 拉滴答未完成任务 → 对账（完成/删除/去标签）
  → 结算昨天的计划项（勾了才记工时，没勾视为没做、余量回池）
  → 算今天剩余容量（默认值按时间折算，你显式填的不折算）
  → 排期 → 落库（版本+1）→ 写回滴答「⏱ 今日计划」
```

写回是幂等的：`plan_item.dida_task_id` 快路径 + `content=ref:<taskId>;day:<date>` 追溯标记；已勾选的项绝不覆盖、绝不删除。

## 测试

```bash
pnpm api:test      # 42 条：22 条调度器 golden case + 对账 + 闭环 + 接口冒烟
pnpm api:lint      # ruff
pnpm test:unit     # 前端单测
pnpm build         # 类型检查 + 构建
```

调度器测试断言的是 `(task_id, day, minutes)` 三元组；另有架构约束测试，禁止 `scheduler/` 里出现 HTTP/ORM 依赖和 `datetime.now()`。

## 已知限制

- 单用户本地部署，无登录、无多用户数据隔离。
- 滴答没有 webhook，状态同步发生在"打开页面/手动刷新"时。
- 一个任务在"进度推算"和"勾选累计"之间做取大近似，不追求精确。
- 进度百分比与工时并非线性关系（最后 10% 可能占一半时间），这是近似的固有误差。
