# CodeBase Memory MCP 全 Hermes 工作链路接入方案

> 编写时间：2026-06-27
> 研究角色：朱雀
> 基于：`~/.hermes` 已索引（95,465 节点 / 238,142 边）| v0.8.1

---

## 0. 现状快照

| 项 | 值 |
|---|---|
| 二进制 | `~/.local/bin/codebase-memory-mcp` (v0.8.1) |
| 主 config | `config.yaml` → `mcp_servers.codebase-memory` ✅ 已配 |
| 白虎 profile | `profiles/baihu/config.yaml` → `mcp_servers.codebase-memory` ✅ 已配 |
| 青龙 profile | `profiles/qinglong/config.yaml` → 未配 |
| 朱雀 profile | `profiles/zhuque/config.yaml` → 未配 |
| 玄武 profile | `profiles/xuanwu/config.yaml` → 未配 |
| PATH | `~/.local/bin/` 不在默认 PATH → MCP command 用全路径 `"/Users/loyuruan/.local/bin/codebase-memory-mcp"` |
| 当前会话 | 配置已写入但需新会话才加载工具 |

**当前会话已有**：CRG (code-review-graph) MCP 工具、Rainevo (gbrain) MCP 工具均可用。CodeBase Memory 本会话还不可见。

---

## 1. 现有工具格局与分工

### 1.1 四工具对比

| 维度 | CodeBase Memory MCP | CRG (Code Review Graph) | Rainevo (gbrain) | SmallCode CLI |
|---|---|---|---|---|
| **核心能力** | 图索引 + Cypher 查询 + 变化检测 | 结构化代码审查 + 影响分析 + Wiki 生成 | 持久化知识图谱 + 调用追踪 + 文档沉淀 | 本地小模型编码执行 |
| **覆盖语言** | 158 语言 (Hybrid LSP) | 主流语言 (tree-sitter) | 代码调用图 (tree-sitter) | 通过 LLM 理解任意语言 |
| **索引方式** | 纯 C 静态二进制，文件系统扫描 + 实时索引 | uvx Python，SQLite + 图分析 | Postgres/PGLite，持久化知识 | N/A (CLI工具，不索引) |
| **速度** | ~7s 索引 6,673 文件，查询 <1ms | ~20-60s 构建, 查询中等 | gbrain 查询毫秒级 | 取决于模型推理速度 |
| **MCP 工具数** | 14 | 30+ | 很多（gbrain MCP） | 否（只走 CLI） |
| **可变性** | 纯静态分析，0 LLM token | Python 代码分析管线 | LLM + DB 混合 | LLM 驱动 |
| **LLM 消耗** | 0（纯静态） | 低（分析时少量调用, e.g. 27B review） | 中（结晶/合成时调 LLM） | 高（编码任务） |
| **资源消耗** | 极低（C 静态二进制） | 中等（Python + SQLite） | 中等（Postgres/PGLite） | 本地模型推理 |
| **变化检测** | ✅ `detect_changes` 基于 git diff | ✅ `detect_changes` 基于图分析 | ❌ 无 | ❌ |
| **架构概览** | ✅ `get_architecture` | ✅ `get_architecture_overview` + communities + flows | ❌ 无 | ❌ |
| **调用链** | ✅ `trace_path` (BFS, depth=N) | ✅ `traverse_graph` + `query_graph` | ✅ `code_callers` / `code_flow` / `code_callees` | ❌ |
| **搜索** | ✅ `search_graph` / `search_code` (bundled embedding) | ✅ `semantic_search_nodes` / `query_graph` | ✅ `query` (hybrid search) | ❌ |
| **ADR** | ✅ `manage_adr` | ❌ | ❌ | ❌ |
| **审查专用** | 有变化检测但非审查链路 | ✅ review_gate 主引擎 + 30+ 审查专用工具 | ❌ 不参与审查 | ❌ |
| **持久化知识** | ❌ 即时索引 | ❌ 即时构建 | ✅ 持久化 + 结晶 | ❌ |

### 1.2 功能重叠矩阵（关键）

```
detect_changes:      CodeBase Memory 🔄 CRG            → 分工见§2.1
trace_path:          CodeBase Memory 🔄 Rainevo          → 分工见§2.2
get_architecture:    CodeBase Memory 🔄 CRG              → 分工见§2.3
search_graph:        CodeBase Memory 🔄 Rainevo 🔄 CRG   → 分工见§2.4
```

---

## 2. 重叠功能的分工方案

### 2.1 `detect_changes` — CodeBase Memory vs CRG

**CRG detect_changes** 是审查流程的核心入口：输出风险评分、affected functions/flows/communities、test coverage gaps。它提供的是**审查导向的结构化分析**——直接对接 `review_gate.sh` 中的 CRG+27B 审查管线。

**CodeBase Memory detect_changes** 是轻量级变化检测：基于 git diff 输出受影响符号 / 风险评分。它提供的是**快速影响预览**——适合派工前快速了解改动范围。

**分工原则**：

| 场景 | 工具 | 理由 |
|---|---|---|
| 审查派工前（大象）：快速判断改动风险 | **CodeBase Memory detect_changes** | 轻量 <10ms，不阻塞 |
| 审查门禁（白虎/青龙）：review_gate 所需的结构化审查 | **CRG detect_changes** | 与 CRG+27B 审查管线深度集成 |
| 执行过程中（青龙）：改代码前判断影响范围 | **CodeBase Memory detect_changes** | 轻量，快速反馈 |
| 交叉验证（白虎）：CodeBase 结果 vs CRG 结果 | **两者同时** | 不同引擎交叉检查 |

**规则**：review_gate 链路不改，CRG 保持审查主引擎地位。CodeBase Memory 用于派工前/执行前/交叉验证场景。

### 2.2 `trace_path` — CodeBase Memory vs Rainevo `code_callers`/`code_flow`

**Rainevo code_callers/code_flow** 基于持久化的代码知识图谱（tree-sitter 调用图）。它提供的是**持久化 + 精确的调用关系**——Rainevo 的索引会持续更新并结晶，能回答"某个函数被谁调用"这类精确问题时无需重新索引。

**CodeBase Memory trace_path** 基于即时代码索引（BFS 遍历）。它提供的是**即时代码库快照**——适合新克隆仓库或未持久化索引的场景。

**分工原则**：

| 场景 | 工具 | 理由 |
|---|---|---|
| 对已索引仓库（如 ~/.hermes）查调用链 | **CodeBase Memory trace_path** | 更快（~1ms vs Rainevo 的混合检索），0 LLM 消耗 |
| 查持久化知识图谱中的跨会话调用关系 | **Rainevo code_callers/flow** | Rainevo 有结晶和持久化 |
| 新仓库首次分析 | **CodeBase Memory trace_path** | 即时索引，无需等待 Rainevo 同步 |
| 需要 BFS 深度遍历（depth=N 的调用链） | **CodeBase Memory trace_path** | 原生支持 depth 参数 |
| 需要精确符号定义查询 | **Rainevo code_def** | Rainevo 的 code_def 更精确 |
| 需要引用全量搜索（含注释/字符串） | **Rainevo code_refs** | Rainevo 特有的大范围引用搜索 |

**规则**：对已索引项目优先用 CodeBase Memory trace_path 做即时调用链分析。Rainevo 代码图用于持久化知识查询和精确符号解析。

### 2.3 `get_architecture` — CodeBase Memory vs CRG

**CRG get_architecture_overview** 基于 community detection（Leiden 算法）提供架构鸟瞰：社区划分、耦合警告、跨社区边。它输出的是**结构化的架构洞察**——适合深度架构分析。

**CodeBase Memory get_architecture** 基于项目的目录结构和代码依赖，输出高层架构概览。它提供的是**快速目录级架构图**。

**分工原则**：

| 场景 | 工具 | 理由 |
|---|---|---|
| 新仓库快速了解目录结构 | **CodeBase Memory get_architecture** | 轻量即时 |
| 深度架构评审（社区耦合、架构违反） | **CRG get_architecture_overview** | 社区检测 + 警告 |
| 执行前了解模块边界 | **CodeBase Memory get_architecture** | 快速，不阻塞 |
| 研究阶段多仓库架构对比 | **CodeBase Memory get_architecture** | 轻量，多仓库快速 |

**规则**：CodeBase Memory 用于快速架构概览（执行前/研究前），CRG 用于深度架构评审（审查门禁时）。

### 2.4 `search_graph` / `search_code` — CodeBase Memory vs Rainevo vs CRG

**CodeBase Memory search_graph** 基于图结构的语义搜索，0 LLM 消耗。
**Rainevo query** 基于向量 + 关键字混合搜索，结合时间、情绪等多维度排序。
**CRG semantic_search_nodes** 基于 FTS5 或向量嵌入的代码搜索。

**分工原则**：

| 场景 | 工具 | 理由 |
|---|---|---|
| 纯粹代码搜索（符号名、关键词） | **CodeBase Memory search_code** | 最轻量，bundled embedding |
| 图结构查询（Cypher-like 模式） | **CodeBase Memory query_graph** | 原生图查询 |
| 持久化知识搜索（含结晶信息） | **Rainevo query** | Rainevo 有知识和时间维度 |
| 审查时搜索受影响符号 | **CRG semantic_search_nodes** | 与 CRG 审查流程上下文一致 |

---

## 3. 各角色接入场景

### 3.1 大象（调度/路由/汇总）

当前链路：大象是决策中心，负责派工前理解任务范围、派工后验证结果。

**接入点**：

| 场景 | 当前做法 | 接入后 | 工具 | 增益 |
|---|---|---|---|---|
| 派工前了解被改模块的依赖 | 依赖 memory / 经验 / 临时问 | 快速镜像 `get_architecture` + `trace_path` | `get_architecture`, `trace_path` | 减少派工失误 |
| 审阅结果时交叉验证代码结构 | 手动读 diff / 问执行角色 | 快速查 `search_graph` 验证 | `search_graph` | 提高验证速度 |
| 评估任务难度（L4 判定时） | 凭文件数、diff 行数估算 | `get_architecture` 看跨模块范围 | `get_architecture` | 更准确的难度判定 |
| 跨 profile 改动前看全局受影响范围 | 无（凭经验） | `search_graph` + `trace_path` | `search_graph`, `trace_path` | 减少越界 commit |
| 快速回答主公关于代码结构的问答 | 读文件 / 问 gbrain | `search_code` 直答 | `search_code` | 秒级回复 |

**关键价值**：大象作为非执行角色，CodeBase Memory 的 0 LLM token 消耗让其可以在派工决策中自由使用，**不增加** LLM 成本。

**配置方案**：大象跑在默认 profile（main session），**不需要**额外配置——主 config.yaml 已配 `mcp_servers.codebase-memory`。新会话自动加载。

### 3.2 青龙（中等/困难执行）

当前链路：执行前靠 brief 描述，执行中靠 LLM 自身能力理解代码。

**接入点**：

| 场景 | 当前做法 | 接入后 | 工具 | 增益 |
|---|---|---|---|---|
| 编码前查调用链/依赖关系 | LLM 可能产生幻觉 | `trace_path` 精确查调用链 | `trace_path` | 消除幻觉 |
| 复杂改动前做影响范围分析 | 凭经验 / 手动 grep | `detect_changes` 快速分析 | `detect_changes` | 减少遗漏 |
| 多文件重构时找引用 | LLM 上下文可能不够 | `search_graph` + `query_graph` | `search_graph`, `query_graph` | 精确找引用 |
| 死代码检测 | 无（凭经验） | `query_graph` / `search_graph` 查孤立节点 | `query_graph` | 安全删除 |
| 改参数前查所有引用处 | 手动 grep | `search_code` 快速定位 | `search_code` | 秒级 |

**配置方案**：青龙 profile 当前未配 codebase-memory，有三个可选方案：

| 方案 | 描述 | 优点 | 缺点 |
|---|---|---|---|
| **A: 继承主会话** | 设 `inherit_mcp_toolsets: true` | 零配置，主 config 改一处所有角色生效 | 增加青龙 MCP 工具集大小（可能多加载不需要的工具） |
| **B: profile 独立配** | 在 qinglong config.yaml 加 `mcp_servers.codebase-memory` | 精确控制青龙可用工具 | 每改一个角色都要加一次 |
| **C: CRG 已有继承** | 不配 codebase-memory，靠 CRG 已有功能 | 零改动 | CRG 无即时索引，代码理解速度慢 |

**推荐：方案 B**。CodeBase Memory 是纯 C 静态二进制，资源极低，独立配置不造成负担。精确控制哪个角色有哪些 MCP 工具，保持配置清晰。

### 3.3 朱雀（研究/方案）

当前链路：研究新仓库时无即时代码索引工具，依赖 CRG（但 CRG 主要面向审查场景）。

**接入点**：

| 场景 | 当前做法 | 接入后 | 工具 | 增益 |
|---|---|---|---|---|
| 新仓库/新模块首次接触做架构概览 | 手动读文件 / 等 CRG 构建 | `index_repository` → `get_architecture` | `index_repository`, `get_architecture` | 即时理解 |
| 研究跨模块影响时追踪调用流 | 手动 grep + 读源码 | `trace_path` | `trace_path` | 自动化 |
| 出方案前分析代码质量/复杂度 | 无 | `get_architecture` + `search_graph` | `get_architecture`, `search_graph` | 数据支撑方案 |
| 做 ADR（架构决策记录） | 无工具支持 | `manage_adr` | `manage_adr` | 结构化记录 |
| 跨服务调用分析 | 手动梳理 | `search_graph` + HTTP 路由自动检测 | `search_graph` | 自动化 |

**配置方案**：朱雀 profile 当前未配 codebase-memory。推荐**方案 B（profile 独立配）**——朱雀需要精确控制 MCP 工具集（朱雀已禁用了 `code_execution` / `delegation` / `messaging` / `computer_use` / `cronjob` / `memory` 等工具集）。加入 codebase-memory 时注意不冲突。

### 3.4 玄武（Wiki/索引）

当前链路：Wiki 编译和索引主要依赖 Rainevo/gbrain，无需实时代码理解。

**接入点**：

| 场景 | 当前做法 | 接入后 | 工具 | 增益 |
|---|---|---|---|---|
| Wiki 编译时分析股票分类的代码关系 | 无（只在文档层面） | `search_graph` 查代码中的分类关系 | `search_graph` | 更准确的 Wiki 关联 |
| 文档生成前理解代码架构 | 手动读源码 | `get_architecture` | `get_architecture` | 文档更准确 |
| 跨模块文档引用验证 | 人工校验 | `trace_path` 验证调用链 | `trace_path` | 减少文档错误 |
| ADR 管理 | 无 | `manage_adr` | `manage_adr` | 结构化管理 |

**配置方案**：玄武 profile 当前未配 codebase-memory。**推荐低频使用，暂不配置**——玄武的主要工作（Wiki 编译/提炼/索引）是 Rainevo 范畴。如后续发现 Wiki 编译频繁需要代码架构信息，再加配置。

### 3.5 白虎（审查/L1执行）

当前链路：审查时走 CRG review_gate，L1 执行时走 SmallCode CLI。CodeBase Memory 已配为默认工具。

**接入点**（已落地，可强化）：

| 场景 | 当前做法 | 可强化方向 | 工具 | 增益 |
|---|---|---|---|---|
| 审查时交叉验证 CRG 结果 | 已配 codebase-memory | 标准化交叉验证流程 | `detect_changes` + CRG | 双引擎更可靠 |
| 执行前查被改符号的引用/调用 | 无 | 加一步 `trace_path` 前置检查 | `trace_path` | 减少越界改动 |
| 架构违反检查 | 无 | `get_architecture` + `search_graph` | `get_architecture`, `search_graph` | 事前发现架构问题 |

**配置方案**：白虎 profile 已配 ✅。需在白虎 SKILL.md 或 review 流程中显式添加交叉验证步骤。

---

## 4. 全链路接入流程图

```
┌─────────────────────────────────────────────────────────────────────────┐
│                      大象 (main session, default)                        │
│                                                                         │
│  派工前: CodeBase Memory get_architecture → 了解模块结构, 评估任务难度     │
│  派工后: CodeBase Memory search_graph → 交叉验证执行角色结果              │
│  问答时: CodeBase Memory search_code → 秒级回复代码结构问题               │
│                                                                         │
│  MCP 配置: 主 config.yaml 已配 (新会话自加载)                             │
└──────────────────────────┬──────────────────────────────────────────────┘
                           │ 派工
                           ▼
┌─────────────────────────────────────────────────────────────────────────┐
│              青龙 (qinglong, L2/L3 执行)                                  │
│                                                                         │
│  执行前: CodeBase Memory trace_path → 精确查调用链/依赖                    │
│         CodeBase Memory detect_changes → 影响范围分析                     │
│  执行中: SmallCode CLI / Codex → 编码实施                                │
│         (执行中不需要 CodeBase Memory — 编码工具独立)                     │
│  执行后: review_gate (CRG) → 审查门禁                                    │
│                                                                         │
│  MCP 配置: 独立配 mcp_servers.codebase-memory                            │
└──────────────────────────┬──────────────────────────────────────────────┘
                           │ 升级/并行派工
                           ▼
┌─────────────────────────────────────────────────────────────────────────┐
│              朱雀 (zhuque, L4 研究/方案)                                  │
│                                                                         │
│  首次接触: CodeBase Memory index_repository → get_architecture → 架构概览│
│  研究方案: CodeBase Memory trace_path → 追踪调用流                        │
│          CodeBase Memory query_graph → 图查询分析                         │
│          CodeBase Memory search_graph → 语义搜索                          │
│          CodeBase Memory manage_adr → ADR 记录                           │
│                                                                         │
│  MCP 配置: 独立配 mcp_servers.codebase-memory                            │
└──────────────────────────┬──────────────────────────────────────────────┘
                           │ 审查
                           ▼
┌─────────────────────────────────────────────────────────────────────────┐
│              白虎 (baihu, 审查/L1 执行)                                   │
│                                                                         │
│  审查前: CodeBase Memory detect_changes → 快速影响预览                    │
│  审查中: review_gate → CRG detect_changes → 结构化审查                    │
│         CRG+27B → 审查结论                                               │
│  交叉验证: CodeBase Memory detect_changes → 与 CRG 交叉验证               │
│  L1 执行: SmallCode CLI → 简单编码                                       │
│         CodeBase Memory trace_path → 前置检查                            │
│                                                                         │
│  MCP 配置: 已配 ✅                                                       │
└──────────────────────────┬──────────────────────────────────────────────┘
                           │ 文档/Wiki
                           ▼
┌─────────────────────────────────────────────────────────────────────────┐
│              玄武 (xuanwu, Wiki/索引)                                     │
│                                                                         │
│  主工作流: Rainevo gbrain → 持久化知识, Wiki 编译                         │
│  辅助: CodeBase Memory get_architecture → 代码架构理解 (按需)              │
│        CodeBase Memory manage_adr → ADR 管理 (按需)                     │
│                                                                         │
│  MCP 配置: 暂不配 (按需)                                                 │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 5. 配置方案

### 5.1 当前各角色配置状态

| 角色 | profile | codebase-memory MCP | inherit_mcp_toolsets | 备注 |
|---|---|---|---|---|
| 大象 | default | ✅ 已配 | 不适用 | 主 config 有完整定义 |
| 青龙 | qinglong | ❌ 未配 | `false` | 需配置 |
| 朱雀 | zhuque | ❌ 未配 | `false` | 需配置 |
| 玄武 | xuanwu | ❌ 未配 | `false` | 暂不配 |
| 白虎 | baihu | ✅ 已配 | `false` | 已配，保持 |

### 5.2 推荐配置变更

#### 青龙 (qinglong/config.yaml)

```yaml
# 新增 mcp_servers 段
mcp_servers:
  codebase-memory:
    command: /Users/loyuruan/.local/bin/codebase-memory-mcp
    args:
    - serve
    timeout: 120
    connect_timeout: 60
```

#### 朱雀 (zhuque/config.yaml)

```yaml
# 新增 mcp_servers 段
mcp_servers:
  codebase-memory:
    command: /Users/loyuruan/.local/bin/codebase-memory-mcp
    args:
    - serve
    timeout: 120
    connect_timeout: 60
```

#### 玄武 (xuanwu/config.yaml)

暂不配置。如后续发现需要，加入同上配置。

### 5.3 为什么不走 `inherit_mcp_toolsets`

当前所有子 profile 的 `inherit_mcp_toolsets` 都是 `false`。理由是：

1. **精确控制**：每个角色有其专用的 MCP 工具集，继承主会话可能导致不需要的 MCP server 被加载（如朱雀不需要 code-review-graph 的 30+ 审查工具）
2. **启动时间**：多个 MCP server 同时启动可能增加子会话启动延迟。CodeBase Memory 是纯 C 二进制，资源极低，但其他 MCP server 可能不同
3. **清晰**：profile 独立配置更易于理解和审计

如果后续发现所有角色都需要相同的 MCP server 集，可以考虑统一 `inherit_mcp_toolsets: true`，但当前更推荐独立配置。

### 5.4 配置注意事项

| 注意事项 | 说明 |
|---|---|
| **PATH 问题** | `~/.local/bin/` 不在默认 PATH，command 必须用全路径 `/Users/loyuruan/.local/bin/codebase-memory-mcp` |
| **会话重启** | MCP server 在会话启动时加载，新增/修改配置后需要新会话才可见。当前会话看不到新加的工具 |
| **资源消耗** | CodeBase Memory 是纯 C 静态二进制，单实例 < 100MB 内存，多个 profile 各加载一个实例共 < 500MB |
| **启动时间** | C 二进制启动 < 50ms，不造成会话启动卡顿 |
| **并发安全** | 多个 profile 都配 codebase-memory 时，每个 profile 会启动各自的实例，互不干扰 |
| **config safety** | Hermes 的 `patch` / `write_file` 拒写 config.yaml，必须用 `hermes config set mcp_servers.codebase-memory.*` 逐字段注册 |

---

## 6. 先验证再铺开的落地步骤

### 阶段 1：青龙验证（第 1 天）

**目标**：验证青龙 + CodeBase Memory 的执行前分析链路

| 步骤 | 操作 | 执行者 |
|---|---|---|
| 1.1 | 配青龙 config.yaml: `mcp_servers.codebase-memory` | 大象 |
| 1.2 | 重启青龙会话，确认 MCP 工具加载 | 大象 |
| 1.3 | 选一个 L2 中等任务，brief 写"编码前先跑 `trace_path` / `search_graph` 理解依赖" | 大象 |
| 1.4 | 青龙执行时验证：trace_path 能正确查到调用链 | 青龙 |
| 1.5 | 对比：不使用 CodeBase Memory 的 baseline vs 使用后的准确度/效率 | 大象 |

**验收标准**：青龙能在执行前 30s 内完成代码理解，LLM 幻觉减少

### 阶段 2：朱雀验证（第 2 天）

**目标**：验证朱雀 + CodeBase Memory 的研究能力增强

| 步骤 | 操作 | 执行者 |
|---|---|---|
| 2.1 | 配朱雀 config.yaml: `mcp_servers.codebase-memory` | 大象 |
| 2.2 | 重启朱雀会话，确认 MCP 工具加载 | 大象 |
| 2.3 | 选一个 L4 研究任务，brief 写"先用 `get_architecture` 了解模块结构，再用 `trace_path` 追调用链" | 大象 |
| 2.4 | 朱雀输出方案时附上 CodeBase Memory 的架构概览截图（或文字描述） | 朱雀 |
| 2.5 | 对比：不使用 CodeBase Memory 的方案研究 vs 使用后的质量差异 | 大象 |

**验收标准**：朱雀方案中的跨模块调用关系更准确，ADR 有代码依据

### 阶段 3：白虎强化（第 3 天）

**目标**：在白虎的 review 流程中加入 CodeBase Memory 交叉验证

| 步骤 | 操作 | 执行者 |
|---|---|---|
| 3.1 | 修改白虎的 SKILL.md 或 review 流程模板，加入"跑 CodeBase Memory detect_changes 交叉验证 CRG 结果"步骤 | 朱雀（L4）+ 青龙（执行） |
| 3.2 | 白虎在审查时，先跑 `detect_changes` 快速预览，再跑复活的 CRG review_gate 门禁 | 白虎 |
| 3.3 | 验证：CRG 和 CodeBase Memory 的结果是否一致 | 大象 |

**验收标准**：白虎每次审查报告附 cross-validation 段，CRG 和 CodeBase Memory 差异 < 5%

### 阶段 4：链路固化（第 4 天）

**目标**：将 CodeBase Memory 的使用固化到各角色的 SKILL.md 和派工模板

| 步骤 | 操作 | 执行者 |
|---|---|---|
| 4.1 | 更新 codebase-memory-mcp SKILL.md：每个角色的具体用法 | 朱雀 |
| 4.2 | 更新 hermes-routing-brain SKILL.md：派工选项表中加 CodeBase Memory | 朱雀 |
| 4.3 | 更新 9 字段 brief 模板：可选段"派工前置分析：CodeBase Memory get_architecture / trace_path" | 朱雀 |
| 4.4 | 更新各角色 SKILL.md 的代码理解段：优先使用 codebase-memory-mcp | 朱雀 |
| 4.5 | 验证全链路：一个完整任务从大象派工 → 青龙执行 → 白虎审查 → 结晶的全流程 | 大象 |

**验收标准**：随机选一个 L2-L3 任务，全链路跑通且各角色正确使用 CodeBase Memory

### 阶段 5：玄武可选（第 7 天）

**目标**：评估玄武是否需要 CodeBase Memory

| 步骤 | 操作 | 执行者 |
|---|---|---|
| 5.1 | 观察玄武的 Wiki 编译过程中是否出现"需要代码架构信息"的需求 | 大象 |
| 5.2 | 如需，同青龙/朱雀方案配置 | 大象 |

---

## 7. 风险评估

### 7.1 正向效应

- **0 LLM token 消耗**：所有代码理解操作不增加 LLM 成本
- **极低资源**：纯 C 二进制，多 profile 独立实例 < 500MB 总体内存
- **启动快**：< 50ms 启动时间
- **无需联网**：纯本地，不依赖外部 API
- **交叉验证**：与 CRG 不同的引擎，发现差异 → 发现真实 bug

### 7.2 潜在风险

| 风险 | 等级 | 缓解措施 |
|---|---|---|
| 多 profile 各启动一个实例，累计内存 | 低 | C 二进制 < 100MB/实例，4 个实例 < 400MB，可接受 |
| MCP server 稳定性 | 低 | C 静态二进制高度稳定，v0.8.1 已验证 |
| 与 Rainevo 功能混淆 | 中 | 明确分工原则写入本 skill + 各角色 SKILL.md |
| 与 CRG 审查链路冲突 | 低 | review_gate 链路不改，CodeBase Memory 只做辅助 |
| 新增 MCP server 导致会话启动变慢 | 低 | < 50ms 启动，可忽略 |

### 7.3 资源估算

```
每 profile 新增资源:
  - 磁盘: ~5MB (二进制)
  - 内存: ~80-100MB (每个实例)
  - CPU: 索引时全核 ~7s，查询时几乎 0

如果为 4 个角色 (default + qinglong + zhuque + baihu) 全部配置:
  - 总计内存: ~320-400MB
  - 总计磁盘: ~20MB (4 个实例同一二进制，磁盘共享)
```

---

## 8. 各角色 SKILL.md 中的用法模板

### 大象派工前用法（添加到 hermes-routing-brain）

```markdown
### §派工前代码理解（CodeBase Memory）

派工前可选择性运行 CodeBase Memory 了解目标模块结构：

```bash
# 查看目标模块的架构概览
codebase-memory-mcp cli get_architecture '{"project": "PROJECT_NAME"}'

# 查特定函数的调用链
codebase-memory-mcp cli trace_path '{"project": "PROJECT_NAME", "function_name": "target_fn", "depth": 3}'

# 搜索目标模块的相关符号
codebase-memory-mcp cli search_code '{"project": "PROJECT_NAME", "pattern": "search_term"}'
```

使用原则：
- **非阻塞**：上述操作 < 1s，不造成派工延迟
- **按需使用**：只在 `brief 边界不清` / `跨模块` / `目标模块大象不熟悉` 时使用
- **结果不落入 brief**：CodeBase Memory 的输出仅供大象决策，不写入派工 brief
- **CRG 链路不动**：不替代 review_gate 的 CRG 审查管线
```

### 青龙执行前用法（添加到 coding-agent / qinglong SKILL.md）

```markdown
### 执行前代码理解

编码前可选择性运行以下操作：

1. 查目标函数调用链：`codebase-memory-mcp cli trace_path '{"project":"PROJECT_NAME","function_name":"fn","depth":3}'`
2. 查影响范围：`codebase-memory-mcp cli detect_changes '{"project":"PROJECT_NAME"}'`
3. 搜引用处：`codebase-memory-mcp cli search_code '{"project":"PROJECT_NAME","pattern":"symbol_name"}'`

目的：减少 LLM 幻觉，确保改动不影响不该改的路径。
```

### 朱雀研究前用法（添加到 zhuque / 研究类 skill）

```markdown
### 研究前代码理解

研究新模块/新仓库时：

1. 首次接触跑架构概览：`codebase-memory-mcp cli get_architecture '{"project":"PROJECT_NAME"}'`
2. 看模块间的调用流：`codebase-memory-mcp cli trace_path '{"project":"PROJECT_NAME","function_name":"entry_fn","depth":4}'`
3. 语义搜索相关代码：`codebase-memory-mcp cli search_code '{"project":"PROJECT_NAME","pattern":"search_term"}'`
4. 图查询复杂关系：`codebase-memory-mcp cli query_graph '{"project":"PROJECT_NAME","query":"...","filter_kind":"..."}'`

输出建议：朱雀方案中可引用 CodeBase Memory 的分析结果作为依据（引自 CodeBase Memory <工具名>）。
```

---

## 9. 总结

| 维度 | 结论 |
|---|---|
| CodeBase Memory 定位 | 替代 CodeGraph 后的**即时代码理解主力 MCP**，补充 CRG 审查链路 |
| 与 CRG 分工 | CRG 保持审查主引擎；CodeBase Memory 做派工前/执行前/交叉验证 |
| 与 Rainevo 分工 | Rainevo 保持持久化知识/结晶；CodeBase Memory 做即时代码索引 |
| 优先接入角色 | 青龙（执行前理解）> 朱雀（研究前理解）> 白虎（强化交叉验证）|
| 资源成本 | 极低，4 profile < 400MB 内存 |
| 风险等级 | 低（0 token 消耗，C 静态二进制，review_gate 链路不碰）|
| 接入周期 | ~4 天（分 4 阶段，先验证再铺开）|
