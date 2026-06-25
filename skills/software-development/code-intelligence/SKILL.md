---
name: code-intelligence
description: >-
  Route agents to the right code understanding tool based on task type —
  exploration, research, review, architecture analysis, dead code detection,
  or call chain tracing. Covers codebase-memory-mcp (recommended primary),
  CRG (review gate), Rainevo code_callers (gbrain), and legacy tools.
triggers:
  - code intelligence
  - 代码理解
  - 代码分析
  - architecture analysis
  - call graph
  - 代码结构
  - 知识图谱
  - code knowledge graph
  - codebase analysis
  - 代码探索
  - 新仓库
  - 陌生模块
  - 代码审查
  - dead code
  - 死代码
  - ADR
  - 架构分析
  - function analysis
  - 调用链
tags:
  - code-intelligence
  - architecture
  - code-analysis
  - tool-selection
  - call-graph
related_skills:
  - hermes-review-gate
  - codebase-memory-mcp
  - supremeformless-scoring
  - technical-forecast
references:
  - codebase-memory-vs-understand-anything.md
---

# Code Intelligence — 代码理解工具选择路由

> 根据任务类型选择正确的代码理解工具。本 skill 不是某个工具的教程，而是**路由决策指南**。

---

## 当前工具栈状态

| 工具 | 状态 | 类型 | 适合场景 |
|------|------|------|---------|
| **codebase-memory-mcp** ⭐推荐 | ✅ 活跃 (v0.8.1) | 纯 C MCP (14 tools) | 通用代码理解：架构、调用链、死代码、搜索 |
| **CRG** ✅ 活跃 | 已集成 (2.3.6) | Python MCP (22+ tools) | 代码审查 gate (review_gate.sh) |
| **Rainevo code_callers** ✅ 活跃 | 已集成 | MCP (gbrain) | 快速调用图查询，无需索引 |
| **Understand-Anything** ❌ 已清理 | 已删除 | pnpm plugin (非 MCP) | 已迁移到 codebase-memory-mcp（onboarding 文档等独占能力也已覆盖） |
| **CodeGraph** ❌ 退役 | `.disabled/` | npm 包 | 功能完全被 codebase-memory-mcp 覆盖 |

> 详细对比见 `references/codebase-memory-vs-understand-anything.md`

---

## 决策矩阵

| 你的任务 | 推荐工具 | 说明 |
|----------|---------|------|
| 探索陌生代码库架构 | **codebase-memory-mcp** (`get_architecture`, `trace_call_path`) | 秒级出架构概览，不消耗 LLM tokens |
| 追踪函数调用链 | **codebase-memory-mcp** (`trace_call_path`) 或 **Rainevo** (`code_callers`) | Rainevo 更快（已有数据），codebase-memory-mcp 更详细 |
| 代码审查 / PR 评审 | **CRG** (`detect_changes`, `get_review_context`) | 深度嵌入 review_gate.sh 流程 |
| 死代码检测 | **codebase-memory-mcp** (dead code detection, `refactor_tool`) | 当前唯一解决方案 |
| 语义搜索代码（模糊概念） | **codebase-memory-mcp** (`semantic_query`) | 内置 nomic-embed-code，无需额外安装 |
| 架构决策记录 (ADR) | **codebase-memory-mcp** (`manage_adr`) | 唯一方案，CRUD 持久化 |
| 快速符号查找 | **Rainevo** (`code_def`) 或 **CRG** (`semantic_search_nodes`) | 已有数据，亚秒级 |
| 跨服务 HTTP 路由分析 | **codebase-memory-mcp** (HTTP_CALLS, 6 framework extractors) | 唯一方案 |
| 新手 onboarding 文档 | **codebase-memory-mcp** (search_code/architecture) | 已覆盖，U-A 已清理 |
| 业务领域流程提取 | **codebase-memory-mcp** (trace_path/get_architecture) | 已覆盖，U-A 已清理 |
| Wiki 知识图谱 | **CRG** (generate_wiki) 或 Rainevo (gbrain) | CRG 自动生成社区 Wiki 页面 |

---

## 角色映射

| 角色 | 推荐组合 | 备注 |
|------|---------|------|
| **朱雀**（研究/方案） | codebase-memory-mcp + 必要时查 Rainevo | 探索新模块、理解架构、出方案边界 |
| **青龙**（执行） | codebase-memory-mcp + CRG (变化检测) | 改代码前查调用者、改后查影响范围 |
| **白虎**（审查） | CRG (detect_changes) + codebase-memory-mcp (交叉验证) | CRG 是审查流程主工具，codebase-memory-mcp 补充死代码/跨服务分析 |
| **玄武**（文档/Wiki） | CRG (generate_wiki) + Rainevo (gbrain) | 代码社区 Wiki 生成 + 知识库编译 |

---

## 工具详解

### codebase-memory-mcp（推荐主要工具）

**定位**：高性能 MCP 代码知识图谱服务器。纯 C 静态编译，158 语言 tree-sitter + Hybrid LSP。

**核心能力：**
- `get_architecture` — 单调用获得语言、包、入口、路由、热点、边界、社区
- `trace_call_path` — 双向 BFS 调用链追踪（depth=5, <10ms）
- `search_graph` — 按标签/名称/文件/度的结构化搜索
- `semantic_query` — 向量搜索（bundled nomic-embed-code, 40K tokens, 768d int8）
- `detect_changes` — git diff → 受影响符号 + 风险分级
- `query_graph` — Cypher-like 读查询
- 死代码检测 — 零调用者函数（排除入口点）
- `manage_adr` — 架构决策记录 CRUD
- 跨服务 HTTP/跨仓库 edges
- Louvain 社区检测

**安装：**
```bash
curl -fsSL https://raw.githubusercontent.com/DeusData/codebase-memory-mcp/main/install.sh | bash
codebase-memory-mcp install
```

**Hermes 集成（config.yaml）：**
```yaml
mcp_servers:
  codebase-memory:
    command: "codebase-memory-mcp"
    args: ["serve"]
```

**自动索引（推荐）：**
```bash
codebase-memory-mcp config set auto_index true
```

### CRG（代码审查专用）

**定位**：代码审查场景的知识图谱工具，深度嵌入 Hermes review_gate.sh 流程。

**核心能力：**
- `detect_changes` — 变化检测 + 风险评分 + 测试缺口
- `get_architecture_overview` — 架构鸟瞰
- `get_impact_radius` — 变化影响范围
- `get_hub_nodes` / `get_bridge_nodes` — 架构热点/瓶颈
- `generate_wiki` — 自动生成代码社区 Wiki
- `get_suggested_questions` / `get_surprising_connections` — 审查辅助

**使用方式**：通过 `scripts/review_gate.sh` 自动触发，或直接调 MCP 工具。

**skill 参考**：`hermes-review-gate`。

### Rainevo code_callers/code_callees（gbrain 调用图）

**定位**：无需安装、无需索引的快速调用图查询。数据来自 gbrain 的 content_chunks。

**何时用**：需要快速查一个符号的调用者/被调用者，且 gbrain 已索引该仓库时。

```text
mcp_rainevo_code_callers(symbol="funcName")
mcp_rainevo_code_callees(symbol="funcName")
mcp_rainevo_code_def(symbol="funcName")
mcp_rainevo_code_refs(symbol="funcName")
mcp_rainevo_code_flow(entry_point="funcName")
mcp_rainevo_code_blast(symbol="funcName")
```

### Understand-Anything（已清理，由 codebase-memory-mcp 替换）

**定位**：已物理删除（仓库、skill、cron、registry 条目全量清理）。  
**替换方案**：所有代码理解需求由 `codebase-memory-mcp` 覆盖。
- 代码索引/架构/调用链 → `codebase-memory-mcp` 14 个工具
- 代码审查 → CRG (review_gate.sh)
- 符号搜索 → Rainevo code_callers / CRG semantic_search

### CodeGraph（已退役）

功能完全被 codebase-memory-mcp 覆盖。不再使用。

---

## 陷阱与注意事项

1. **不要同时跑两个全量索引**：codebase-memory-mcp 和 CRG 都建索引，但索引数据不共享。codebase-memory-mcp 的 SQLite DB 是可提交 git 的（`.codebase-memory/graph.db.zst`），CRG 的 `.code-review-graph/` 则否。
2. **死代码检测结果**不替代人工判断：codebase-memory-mcp 的死代码检测基于调用图，可能误报（动态调用、反射、插件注册）。
3. **codebase-memory-mcp 首次索引**对大型仓库可能耗时（Linux 内核 3min），但之后增量同步极快（~4x 加速）。
4. **Understand-Anything 首次 run 很贵**：多 agent pipeline 消耗大量 tokens。用本地模型 + `--full` 代替增量可控制成本。
5. **Rainevo code_callers 依赖 gbrain**：只有 gbrain 已索引源码的仓库才有数据。新仓库先用 codebase-memory-mcp。
6. **CRG review gate 是审查流程主工具**，不要绕过它直接用其他工具做审查结论。
