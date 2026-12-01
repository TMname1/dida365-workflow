# AGENTS.md — 仓库协作规则

## 代码阅读：crg（code-review-graph）优先

本仓库已安装 code-review-graph，并在根目录建好知识图谱（MCP 服务名 `code-review-graph`）。
**任何涉及"读代码、找实现、查调用关系、评估改动影响"的任务，必须先走 crg，禁止一上来就 grep / 全量 Read 源码。**

强制顺序：

1. `get_minimal_context_tool`（约 100 token）——入口。返回图谱统计、风险分、主要 community/flow 与建议的下一步工具。若返回 `not_ready` 或 commit 不匹配，先 `build_or_update_graph_tool` 再继续。
2. 定位实体：`semantic_search_nodes_tool`（按名/关键词搜 Function / Class / File / Test），或 `query_graph_tool` 的 `file_summary` / `children_of`。
3. 看关系：`query_graph_tool` 的 `callers_of` / `callees_of` / `references_to` / `importers_of` / `tests_for` / `handlers_of`；改动影响面用 `get_impact_radius_tool` / `get_affected_flows_tool`。
4. 只有在 crg 给出候选文件/行号之后，才用 `Read` / `Grep` 读具体实现做精确确认。

**允许跳过 crg 的例外**：读非代码文件（`.md`、`.env`、配置、SQL 迁移）、已知精确路径的单文件小改、crg 返回空结果或报错时（此时降级到 Grep/Read，并在回复里说明）。

## 图谱维护

CLI 已在 PATH（`code-review-graph`，MCP 全局配置在 `~/.workbuddy/mcp.json`）。

```bash
code-review-graph update     # 增量更新（改了代码后跑，秒级）
code-review-graph build      # 全量重建
code-review-graph status     # 节点/边/语言/构建 commit
```

规则：开始一个新的代码阅读任务前，若距上次构建已有代码改动（`git status` 有变更，或切过分支），先 `update` 一次，避免读到过期关系。
