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

## 重叠功能分工

> 四个工具在某些场景功能重叠。以下给出每对重叠的**明确分工原则**。

### detect_changes：CodeBase Memory vs CRG

| 场景 | 工具 | 理由 |
|------|------|------|
| 审查派工前（大象）快速判断改动风险 | **CodeBase Memory** | 轻量 <10ms，不阻塞 |
| 审查门禁（白虎/青龙）review_gate 结构化审查 | **CRG** | 与 CRG+27B 审查管线深度集成 |
| 执行过程中（青龙）改代码前判断影响范围 | **CodeBase Memory** | 轻量，快速反馈 |
| 交叉验证白虎审查结果 | **两者同时** | 不同引擎交叉检查 |

> **纪律**：review_gate 链路不改，CRG 保持审查主引擎地位。CodeBase Memory 用于派工前/执行前/交叉验证。

### trace_path：CodeBase Memory vs Rainevo

| 场景 | 工具 | 理由 |
|------|------|------|
| 已索引仓库查即时调用链 | **CodeBase Memory** | 更快 (~1ms)，0 LLM 消耗 |
| 查持久化知识图谱的跨会话调用关系 | **Rainevo** `code_callers/code_flow` | 有结晶和持久化 |
| 新仓库首次分析 | **CodeBase Memory** | 即时索引，无需等待同步 |
| 需要 BFS 深度遍历（depth=N） | **CodeBase Memory** | 原生 depth 参数 |
| 精确符号定义 | **Rainevo** `code_def` | 语义更精确 |
| 全量引用搜索（含注释/字符串） | **Rainevo** `code_refs` | 特有的大范围搜索 |

### get_architecture：CodeBase Memory vs CRG

| 场景 | 工具 | 理由 |
|------|------|------|
| 新仓库快速了解目录结构 | **CodeBase Memory** | 轻量即时 |
| 深度架构评审（社区耦合、架构违反） | **CRG** community detection | 社区检测 + 警告 |
| 执行前了解模块边界 | **CodeBase Memory** | 快速，不阻塞 |
| 研究阶段多仓库架构对比 | **CodeBase Memory** | 轻量，多仓库快速 |

### search_graph/search_code：三工具

| 场景 | 工具 | 理由 |
|------|------|------|
| 纯粹代码搜索（符号名、关键词） | **CodeBase Memory** | bunded embedding，最轻量 |
| 图结构查询（Cypher-like） | **CodeBase Memory** `query_graph` | 原生图查询 |
| 持久化知识搜索（含结晶信息） | **Rainevo** `query` | 有知识和时间维度 |
| 审查时搜索受影响符号 | **CRG** `semantic_search_nodes` | 与审查流程上下文一致 |

---

## 角色映射

### MCP 配置现状（2026-07-07 验证 + 更新）

| 角色 | profile | codebase-memory | CRG | Rainevo |
|------|---------|----------------|-----|---------|
| **大象** | default | ✅ 已配 | ✅ 已配 | ✅ 已配 (HTTP) |
| **青龙** | qinglong | ❌ 待配 (Step 2) | ❌ 未配 | ❌ 未配 |
| **朱雀** | zhuque | ❌ 待配 (Step 2) | ❌ 未配 | ❌ 未配 |
| **玄武** | xuanwu | ❌ 未配（按需） | ❌ 未配 | ✅ 已配 |
| **白虎** | baihu | ✅ 已配 | ❌ 未配 | ❌ 未配 |

> 2026-07-07 验证：`~/.hermes` 已完成索引（73,567 节点 / 146,534 边），工具可用。青龙/朱雀 profile 配置未完成导致实际工作中 codebase-memory 未被使用。

### 全链路推荐组合

```
派工前 (大象):    CodeBase Memory get_architecture/trace_path → 快速了解模块
执行前 (青龙):    CodeBase Memory trace_path/detect_changes → 精确查影响范围
执行中 (青龙):    SmallCode CLI / Codex → 编码（与代码理解无关）
审查前 (白虎):    CodeBase Memory detect_changes → 快速影响预览
审查门禁 (白虎):  CRG detect_changes → review_gate.sh (CRG+27B)
交叉验证 (白虎):  CodeBase Memory detect_changes + CRG 结果对账
研究 (朱雀):      CodeBase Memory get_architecture/query_graph/search_graph
方案产出 (朱雀):  CodeBase Memory manage_adr → ADR 记录
Wiki (玄武):      Rainevo gbrain → 持久化知识
```

> 完整全链路接入方案见 `codebase-memory-mcp` skill → `references/hermes-full-link-integration-plan.md`

### 全角色用法详表

| 角色 | 场景 | 工具 | 工作流阶段 |
|------|------|------|-----------|
| **大象** | 派工前了解模块结构 | `get_architecture` | 派工前 |
| **大象** | 派工前评估跨模块影响 | `trace_path`, `search_graph` | 派工前 |
| **大象** | 审阅结果时交叉验证 | `search_code` | 派工后 |
| **大象** | 快速回答主公代码结构问答 | `search_code`, `query_graph` | 问答 |
| **青龙** | 编码前查调用链/依赖 | `trace_path` (depth=N) | 执行前 |
| **青龙** | 复杂改动前影响范围分析 | `detect_changes` | 执行前 |
| **青龙** | 多文件重构时找引用 | `search_graph`, `search_code` | 执行前 |
| **青龙** | 死代码检测 | `query_graph` (孤立节点) | 执行前 |
| **朱雀** | 新仓库首次架构概览 | `index_repository` → `get_architecture` | 研究前 |
| **朱雀** | 追踪跨模块调用流 | `trace_path` (depth=4~5) | 研究中 |
| **朱雀** | 图查询复杂关系 | `query_graph` | 研究中 |
| **朱雀** | ADR 记录 | `manage_adr` | 方案产出 |
| **白虎** | 审查前快速影响预览 | `detect_changes` | 审查前 |
| **白虎** | CRG 结果交叉验证 | `detect_changes` (双引擎对账) | 审查中 |
| **白虎** | 架构违反检查 | `get_architecture` + `search_graph` | 审查中 |
| **玄武** | Wiki 时分析代码复杂关系 | `search_graph` (按需) | Wiki 编译 |
| **玄武** | ADR 查阅 | `manage_adr` (按需) | 文档辅助 |

> **关键纪律**：review_gate.sh 的审查链路不动。CodeBase Memory 只做审查前预览和审查后交叉验证，不替代 CRG 的审查结论。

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

**使用方式**：通过 `~/.hermes/scripts/review_gate.sh` 自动触发，或直接调 MCP 工具。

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
