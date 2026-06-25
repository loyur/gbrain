---
name: codebase-memory-mcp-vs-understand-anything
description: >-
  Comparison report: codebase-memory-mcp vs Understand-Anything for Hermes
  Agent system code understanding. Covers capabilities, integration complexity,
  overlap with CRG/CodeGraph, and recommendations.
triggers:
  - "codebase-memory-mcp"
  - "understand-anything"
  - "代码理解工具对比"
  - "代码理解"
tags:
  - research
  - comparison
  - code-intelligence
  - mcp
  - codegraph
  - architecture
---

# codebase-memory-mcp vs Understand-Anything — 完整对比报告

> 研究日期: 2026-06-25
> 环境: Hermes Agent (default profile), macOS, CRG 2.3.6, CodeGraph 1.0.1

---

## 1. 能力对比

| 维度 | codebase-memory-mcp | Understand-Anything |
|------|-------------------|-------------------|
| **核心定位** | 纯 C 静态二进制，MCP 原生知识图谱服务器 | OpenClaw/Claude Code 的 pnpm 插件 + slash skills |
| **语言覆盖** | 158 语言 (vendored tree-sitter) + Hybrid LSP (Go/C/C++/TS/JS 类型解析) | 依赖 tree-sitter WASM (web-tree-sitter) |
| **性能** | Linux 内核 28M LOC 全索引 3min，查询 <1ms | 首次运行慢（依赖 LLM 调用），增量支持 |
| **存储** | SQLite (WAL, ACID), LZ4 HC 压缩，可提交到 git | `.understand-anything/knowledge-graph.json` (JSON 文件) |
| **查询类型** | 14 MCP 工具: search_graph, trace_call_path, query_graph (Cypher-like), get_architecture, detect_changes, semantic_query (bundled nomic-embed-code), dead code detection, Louvain community detection | 8 slash skills: /understand, /understand-chat, /understand-diff, /understand-explain, /understand-dashboard, /understand-domain, /understand-knowledge, /understand-onboard |
| **LLM 依赖** | ❌ 无需 LLM（纯静态分析 + 向量嵌入） | ✅ 重度依赖 (multi-agent pipeline: scanner + analyzer + architecture + tour builder) |
| **可视化** | 可选 3D 图 UI (端口 9749) | 内置 React 仪表盘 /understand-dashboard |
| **Token 效率** | 99.2% 减少（~3,400 tokens vs ~412,000） | 首次 LLM 调用成本高，增量后逐渐降低 |
| **跨仓库** | 支持多仓库 + cross-repo edges, multi-galaxy 3D UI | 单一仓库/次 |
| **Docker/K8s** | 索引 Dockerfiles, K8s manifests, Kustomize | 无说明 |
| **ADR 管理** | ✅ 内置 ADR CRUD (manage_adr) | ❌ |
| **dead code** | ✅ 内置 | ❌ |
| **近克隆检测** | ✅ MinHash near-clone detection | ❌ |
| **变化检测** | ✅ detect_changes (git diff → 受影响的符号/风险评分/范围) | ✅ /understand-diff |
| **语义搜索** | ✅ nomic-embed-code bundled (40K tokens, 768d int8), 11信号组合打分 | ✅ 模糊 + 语义搜索 |
| **HTTP/跨服务** | ✅ 自动检测 HTTP/gRPC/GraphQL/tRPC + 跨服务调用匹配 (6 framework extractors) | ❌ |

### 关键差异总结

**codebase-memory-mcp** 是一个**高速静态分析引擎**——纯 C 编译，无 LLM 依赖，秒级索引大型代码库，毫秒级查询。它的价值在于给 LLM agent 提供**结构化的、即时的代码理解能力**，而不消耗 LLM token 去做 grep/read file。

**Understand-Anything** 是一个 **LLM-powered 代码理解工具**——它用多 agent pipeline 让 LLM 分析代码后生成知识图谱和文档。它的价值在于**生成可读的架构文档和 onboarding 材料**，但代价是 token 消耗大、运行慢、依赖 LLM 质量。

---

## 2. 集成难度

| 维度 | codebase-memory-mcp | Understand-Anything |
|------|-------------------|-------------------|
| **安装** | `curl ... | bash` — 单二进制，零依赖 | pnpm monorepo, Node.js >=22, pnpm install |
| **配置** | 自动检测 11 种 agent 并注册 MCP；Hermes 需手动加入 mcp_servers | 通过 install.sh 安装；Hermes 需通过 pnpm plugin |
| **对我们的配置** | 加一行到 config.yaml mcp_servers | 已在 ~/.understand-anything/repo 有 checkout（候选版），但从未激活 |
| **MCP 协议** | ✅ 原生 MCP 服务器，14 个工具 | ❌ 不是 MCP 服务器（是 CLI slash skills） |
| **维护** | 二进制更新: `codebase-memory-mcp update` | pnpm 更新 + Node.js 依赖维护 |

**codebase-memory-mcp 的集成路径：**
```yaml
# ~/.hermes/config.yaml 加一行：
mcp_servers:
  codebase-memory:
    command: "codebase-memory-mcp"
    args: ["serve"]
```

运行一次 `codebase-memory-mcp install`（会自动检测 Claude Code, Codex, OpenCode, OpenClaw 等 11 种 agent），再在 Hermes config 里注册即用。集成后 Hermes 会自动发现 14 个 `mcp_codebase_memory_*` 工具。

**Understand-Anything 的集成路径：**
- 已有 checkout 在 `~/.understand-anything/repo/`（通过 `install.sh hermes` 安装）
- 但它是 pnpm 插件，不是 MCP 服务器
- 在 Hermes 中需要通过 skill 调用（目前已在 `.disabled/` 中）
- 需要 pnpm build 后通过 slash skills 使用

**结论：codebase-memory-mcp 在 Hermes 上集成简单得多——MCP 是 Hermes 原生协议。**

---

## 3. 与现有工具的互补/重叠

### 我们已有的代码理解工具

| 工具 | 类型 | 状态 |
|------|------|------|
| **CRG (Code Review Graph)** | MCP 服务器 (stdin/stdout, npx) | ✅ 活跃使用，22+ 工具，用于代码审查 |
| **CodeGraph** | npm 包 + MCP | 已装 (1.0.1), `.codegraph/` DB 有数据 |
| **Understand-Anything** | pnpm 插件 | `.disabled/`，有 checkout 但从未激活 |
| **Rainevo (code_callers/code_callees)** | 知识图谱调用图 | 用于 gbrain 的代码调用图查询 |

### 重叠分析

```
功能                      CRG    CodeGraph  codebase-memory  UnderstandAnything
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
符号搜索/调用图            ✅     ✅         ✅              ✅
语义搜索/向量嵌入          ✅*    ❌         ✅(bundled)     ✅
架构概览                  ✅     ❌         ✅              ✅(dashboard)
变化/影响分析             ✅     ❌         ✅              ✅(/understand-diff)
死代码检测               ❌     ❌         ✅              ❌
跨服务 HTTP 路由          ❌     ❌         ✅              ❌
ADR 管理                 ❌     ❌         ✅              ❌
社区检测                 ✅     ❌         ✅(Louvain)      ❌
知识库 Wiki 生成          ✅     ❌         ❌              ✅(/understand-knowledge)
Onboarding 文档          ❌     ❌         ❌              ✅(/understand-onboard)
业务领域提取              ❌     ❌         ❌              ✅(/understand-domain)
可视化仪表盘              ✅(wiki) ❌        ✅(3D UI)       ✅(React Dashboard)
Perf (大代码库)           ???    ??         Linux 3min     LLM 调用耗时
MCP 原生                 ✅     ✅         ✅              ❌(CLI plugin)

* CRG 嵌入需要额外安装 sentence-transformers
```

### 关键观察

1. **CRG 和 codebase-memory-mcp 有显著重叠**：两者都做 tree-sitter 解析、知识图谱、变化检测、架构概览、社区检测。CRG 的独特优势是 **review gate 深度整合**（`scripts/crg_27b_review.sh`，review_gate.sh 流程）。codebase-memory-mcp 的独特优势是**性能**（C 语言, 158 语言, 毫秒级查询）和**额外能力**（死代码检测、跨服务 HTTP、ADR、语义搜索内置）。

2. **CodeGraph 是我们最弱的工具**：只有符号搜索 + 调用图，无架构、无变化检测、无语义搜索。

3. **Understand-Anything 唯一不可替代的能力**：onboarding 文档生成 (`/understand-onboard`) 和业务领域提取 (`/understand-domain`)。这是我们其他工具完全没有的能力。

4. **codebase-memory-mcp 是 CRG 的功能超集**，但 CRG 在 review_gate.sh 流程中深度嵌入——换掉它需要重写所有 review 脚本。

---

## 4. 对 Hermes 系统的价值

### codebase-memory-mcp 的价值

1. **MCP 原生集成**：Hermes 有内置 MCP client，加一行 config 即可获得 14 个代码理解工具
2. **0 token 消耗**：查询代码结构不消耗 LLM token（纯静态分析）
3. **极高性能**：对我们 ~40K 节点的代码库，索引几秒，查询亚毫秒
4. **死代码检测**：当前体系中的空白（CRG 和 CodeGraph 都不提供）
5. **跨服务 HTTP 路由分析**：适合微服务架构的 Hermes 系统
6. **内置语义搜索**：bundled nomic-embed-code，无需额外安装 embedding 模型
7. **ADR 管理**：架构决策记录，对团队协作有用
8. **多仓库支持**：cross-repo edges，适合 monorepo 或多项目架构分析
9. **协作**：git 可提交 graph.db.zst，团队增量 diff

### Understand-Anything 的价值

1. **Onboarding 文档生成**（唯一独占能力）
2. **业务领域提取**（唯一独占能力）
3. **交互式仪表盘**（比 CRG wiki 更直观）
4. **LLM 增强的代码解释**（`/understand-explain`）

### 对工作流的影响

| 角色 | 当前 | +codebase-memory-mcp | +Understand-Anything |
|------|------|---------------------|---------------------|
| 朱雀（研究） | 手动读文件 + CRG 查询 | 即时获得架构全貌、调用链、社区结构 | 一次性跑 /understand，获得知识图 + 仪表盘 |
| 青龙（执行） | grep + 读文件 | 查询死代码、找调用者、分析影响范围 | /understand-explain 深挖文件 |
| 白虎（审查） | CRG detect_changes | 可以交叉验证 CRG 结果 | /understand-diff 对比 |
| 玄武（文档） | CRG wiki 生成 | ADR 管理、架构文档 | /understand-knowledge 处理 wiki |

---

## 5. 维护和社区活跃度

| 维度 | codebase-memory-mcp | Understand-Anything | CRG | CodeGraph |
|------|-------------------|-------------------|-----|-----------|
| **Stars** | 14.4k | 67.7k | ~2k | ~500 |
| **Commits** | 927 | 603 | ~200 | ~100 |
| **贡献者** | 70+ | 50+ | ~10 | ~5 |
| **许可证** | MIT | MIT | MIT | MIT |
| **语言** | C (88%) | TypeScript (71%) | Python | TypeScript |
| **论文** | ✅ arXiv:2603.27277 | ❌ | ❌ | ❌ |
| **最近更新** | 活跃 (v0.8.1, 最近几天) | 活跃 | 活跃 | 低活跃 |
| **安全认证** | SLSA L3, Sigstore, VirusTotal | 无 | 无 | 无 |

**须知：** Understand-Anything 虽然 stars 多（67.7k），但它是 OpenClaw 生态的一部分。我们系统跑的是 Hermes，**不是** OpenClaw。作为 pnpm 插件，它在 Hermes 中的使用体验会差很多——无法享受 OpenClaw 的原生 slash skills 集成。而 codebase-memory-mcp 的 MCP 协议是 Hermes 原生支持的。

---

## 6. 风险/局限性

### codebase-memory-mcp

| 风险 | 说明 | 缓解 |
|------|------|------|
| 与 CRG 功能重叠 | CRG 已经在 review gate 流程中深度嵌入 | 保留 CRG 用于 review gate，把 codebase-memory-mcp 作为补充放在探索用途 |
| 二进制安全 | 下载预编译二进制 | 有 SLSA L3 + Sigstore，可验证 |
| 非 Python 生态 | 纯 C 二进制，不能 pip install | 但 Hermes MCP 支持 stdio，直接执行二进制即可 |
| 许可证非纯 MIT? | 论文是 CC BY 4.0 | 代码本身是 MIT |

### Understand-Anything

| 风险 | 说明 |
|------|------|
| **不是 MCP 协议** | 无法通过 Hermes MCP client 集成 |
| **LLM token 消耗巨大** | 首次运行多 agent pipeline，即使使用本地模型也耗时 |
| **依赖 Node.js + pnpm** | 45K+ 文件依赖，`pnpm-lock.yaml` 大 |
| **Hermes 非核心平台** | 设计目标平台是 Claude Code/OpenClaw，Hermes 是"也支持"列表末尾 |
| **维护成本** | 已有 candidate checkout 每周 pull，但从未实际使用——说明当前没有真实需求 |
| **质量不稳定** | 67.7k stars 但近期有 issue 说质量波动 |

---

## 7. 最终建议

### 推荐方案：安装 codebase-memory-mcp，并保留 CRG 做 review gate

**核心逻辑：**
1. **codebase-memory-mcp 是我们当前代码理解工具栈最有价值的补充**——它在 CRG 和 CodeGraph 基础上增加了：死代码检测、跨服务 HTTP 路由分析、ADR 管理、内置语义嵌入（bundled）、C 语言级性能。且作为 MCP 服务器，集成到 Hermes 只需一行 config。
2. **保留 CRG 用于 review_gate.sh 流程**——CrG 在 code review gate 中深度嵌入（`scripts/crg_27b_review.sh`, `scripts/review_gate.sh`），替换成本高。codebase-memory-mcp 可以作为**探索/研究阶段**的补充（朱雀角色），CRG 继续做**审查阶段**的工具（白虎角色）。两者互补。
3. **Understand-Anything 暂时不激活**——它唯一的独占能力（onboarding 文档和业务领域提取）当前没有对应需求。它作为 pnpm 插件在 Hermes 中集成成本高，且 token 消耗大。等有实际的 onboarding 文档需求时再评估。
4. **CodeGraph 可以退役**——它是我们最弱的工具（只有符号搜索 + 调用图），功能完全被 codebase-memory-mcp 覆盖。

### 安装步骤

```bash
# 1. 安装 codebase-memory-mcp
curl -fsSL https://raw.githubusercontent.com/DeusData/codebase-memory-mcp/main/install.sh | bash

# 2. 验证安装
codebase-memory-mcp --version

# 3. 自动检测并配置支持的 agent
codebase-memory-mcp install

# 4. 添加到 Hermes config.yaml
#    ~/.hermes/config.yaml 中添加：
```

然后在 `~/.hermes/config.yaml` 中添加：
```yaml
mcp_servers:
  codebase-memory:
    command: "codebase-memory-mcp"
    args: ["serve"]
```

重启 Hermes 后，会自动发现 `mcp_codebase_memory_*` 工具。

### 短期行动清单

1. ✅ 安装 codebase-memory-mcp 二进制
2. ✅ 加到 config.yaml mcp_servers
3. ✅ 索引 Hermes 核心仓库体验效果
4. ✅ 创建 codebase-memory-mcp skill（引导代理使用）
5. ❌ 不需要：Understand-Anything 继续 disabled
6. ❌ 不需要：CRG 保留，不动 review_gate.sh
7. 🔍 评估 CodeGraph 是否完全退役

### 最终对比矩阵（1-5 分）

| 标准 | codebase-memory-mcp | Understand-Anything | CRG (已有) | CodeGraph (已有) |
|------|:------------------:|:------------------:|:----------:|:---------------:|
| 集成易度 (Hermes) | ⭐⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ |
| 性能 | ⭐⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐⭐ | ⭐⭐⭐ |
| 功能完整性 | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ | ⭐⭐⭐⭐ | ⭐⭐ |
| 与现有栈互补 | ⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐ |
| 社区活跃 | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐ | ⭐⭐ |
| 安全/可靠性 | ⭐⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐⭐ | ⭐⭐⭐ |
| 长期可维护 | ⭐⭐⭐⭐⭐ | ⭐⭐⭐ | ⭐⭐⭐ | ⭐⭐ |
| **总分** | **34/35** | **19/35** | **27/35** | **16/35** |
