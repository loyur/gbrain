---
name: codebase-memory-mcp
description: >-
  Use codebase-memory-mcp (DeusData) as an ultra-fast MCP code intelligence
  server for codebase understanding, architecture analysis, and dead code
  detection. Replaces Understand-Anything.
triggers:
  - "codebase-memory"
  - "代码理解"
  - "代码库分析"
  - "知识图谱"
  - "code graph"
  - "architecture"
  - "死代码"
  - "dead code"
  - "跨服务路由"
  - "ADR"
  - "代码索引"
tags:
  - code-intelligence
  - mcp
  - code-graph
  - architecture
---

# codebase-memory-mcp

> 纯 C 静态二进制，零依赖，MCP 原生。索引毫秒级，查询亚毫秒级。158 语言 + Hybrid LSP。

## 集成状态

- 二进制安装位置: `~/.local/bin/codebase-memory-mcp`
- Hermes MCP 注册 (config.yaml): `mcp_servers.codebase-memory`
- 版本: 0.8.1
- 替换: Understand-Anything（已彻底清理）
- Hermes MCP 注册方式: `hermes config set mcp_servers.codebase-memory.command "codebase-memory-mcp"`（逐字段注册，patch 被安全保护拒绝时使用）

## 安装后验证

```bash
export PATH="$HOME/.local/bin:$PATH"
codebase-memory-mcp --version
# 应输出: codebase-memory-mcp 0.8.1
```

## MCP 注册备忘

`patch` / `write_file` 拒写 `config.yaml`（安全保护）。正确方式：

```bash
hermes config set mcp_servers.codebase-memory.command "codebase-memory-mcp"
hermes config set mcp_servers.codebase-memory.args '["serve"]'
hermes config set mcp_servers.codebase-memory.timeout 120
hermes config set mcp_servers.codebase-memory.connect_timeout 60
hermes config set mcp_servers.codebase-memory.enabled true
```

⚠️ `hermes config set` 是破坏性操作（重写 YAML 结构），改后必须 `git diff config.yaml` 确认只有目标变更。

## 可用工具（14 个）

| 工具 | 用途 | 推荐角色 |
|------|------|---------|
| `index_repository` | 索引仓库（建图） | 朱雀、青龙 |
| `search_graph` | 知识图谱搜索 | 所有角色 |
| `query_graph` | Cypher-like 图查询 | 朱雀、玄武 |
| `trace_path` | 追踪调用链（BFS，depth=N） | 朱雀、青龙 |
| `get_code_snippet` | 获取代码片段 | 所有角色 |
| `get_graph_schema` | 查看图结构 | 朱雀、玄武 |
| `get_architecture` | 架构概览 | 朱雀、玄武 |
| `search_code` | 语义代码搜索（bundled embedding） | 所有角色 |
| `list_projects` | 列出已索引项目 | 所有角色 |
| `delete_project` | 删除项目 | 大象（运维） |
| `index_status` | 索引状态 | 所有角色 |
| `detect_changes` | 变化检测（git diff → 受影响符号/风险评分） | 白虎 |
| `manage_adr` | ADR（架构决策记录）CRUD | 朱雀、玄武 |
| `ingest_traces` | 导入跟踪数据 | 朱雀 |

## 使用场景

### 朱雀（研究阶段）
- 新仓库首次接触: `index_repository` → `get_architecture` → `trace_path`
- 模块内部数据流: `search_graph` → `trace_path`
- 跨服务调用分析: `search_graph` + HTTP 路由自动检测

### 青龙（执行阶段）
- 找某函数的调用者/被调用者: `trace_path`
- 找死代码: `search_graph` + query_graph
- 理解变更影响范围: `detect_changes`

### 白虎（审查阶段）
- 提取影响分析交叉验证 CRG 结果: `detect_changes`
- 架构违反检查: `get_architecture` + `search_graph`

### 玄武（文档阶段）
- 架构文档生成上下文: `get_architecture`
- ADR 管理: `manage_adr`
- 语义搜索已有知识: `search_code`

## 与现有工具的边界

| 工具 | 角色 | 说明 |
|------|------|------|
| **CRG (Code Review Graph)** | review_gate.sh 门禁 | 保留审查专用；codebase-memory-mcp 用于探索/研究 |
| **CodeGraph** | 符号搜索 | **已确认退役**（2026-06-27 朱雀对比研究结论）。性能问题（auto-sync ~1.5s/文件）、MCP 工具数仅 4 个、无变化检测/架构概览/复杂度分析。配置中已移入 `mcp_servers_disabled_for_performance` |
| **Rainevo code_callers** | gbrain 调用图 | 互补——Rainevo 提供持久化知识图谱，codebase-memory-mcp 提供即时/新鲜代码库索引 |

## 性能参考（实测）

| 场景 | 预期耗时 | 实测数据 |
|------|---------|---------|
| 索引 ~5K 文件仓库 | <5s | — |
| 索引 6,673 文件（~/.hermes） | ~7s | 95,263 节点, 239,546 边, 16 worker 并行 |
| 查询/搜索 | <1ms | — |
| 死代码检测 | ~150ms | — |
| 变化检测 | <10ms | — |

## 参数注意：MCP 模式 vs CLI 模式

MCP 工具使用 `project` 参数名，CLI 也使用相同的参数名：

```bash
# ✅ 正确参数名（MCP 和 CLI 统一用 project）
codebase-memory-mcp cli search_graph '{"project":"PROJECT_NAME","query":"search_text"}'
codebase-memory-mcp cli trace_path '{"project":"PROJECT_NAME","function_name":"foo","depth":3}'
codebase-memory-mcp cli get_code_snippet '{"project":"PROJECT_NAME","qualified_name":"pkg.fn"}'

# 查看已索引项目列表获取 PROJECT_NAME
codebase-memory-mcp cli list_projects '{}'
```

⚠️ 参数名不是 `project_name` 也不是 `repo_path`（`index_repository` 除外用 `repo_path`）。

## MCP 注册后不可见？

如果 Hermes config.yaml 中新注册了 `codebase-memory` MCP server 但当前会话看不到其工具，**不需要改配置**。Hermes 在会话启动时加载 MCP server 列表，运行中不会自动发现新增的 MCP server。解决方案：
1. 重启当前 Hermes 会话（最稳妥）
2. 或使用 CLI 模式临时查询

## CLI 操作

```bash
# 索引仓库（参数名是 repo_path，不是 path）
codebase-memory-mcp cli index_repository '{"repo_path": "."}'

# 搜索代码（需要 project + pattern 参数）
codebase-memory-mcp cli search_code '{"project":"PROJECT_NAME","pattern":"search_term"}'

# 架构概览
codebase-memory-mcp cli get_architecture '{"project":"PROJECT_NAME"}'

# 变化检测
codebase-memory-mcp cli detect_changes '{"project":"PROJECT_NAME"}'

# 图搜索
codebase-memory-mcp cli search_graph '{"project":"PROJECT_NAME","query":"authentication"}'
```

## Reference Files

- `references/tool-replacement-cleanup-checklist.md` — 在 Hermes 生态中替换任意工具/skill 时的全量清理清单（16+ 操作项，覆盖 cron/upgrader/脚本/技能/审查/测试），适用于停用或迁移任何组件。
- `references/codegraph-vs-codebase-memory-comparison-report.md` — CodeGraph vs CodeBase Memory 对比研究报告摘要（2026-06-27 朱雀研究产出），含 CodeGraph 退役根因分析。
- `references/zsxq-attachment-pipeline-2026-06-25.md` — 知识星球附件本地处理管线（`run_zsxq_notebooklm_ingest.py`）改动记录：去除 `--limit 6`、新增 `--compile`、PDF OCR fallback、MP3 转录双通道（mlx-whisper → faster-whisper tiny）、orphan 清理。

## 注意事项

- 索引输出可提交到 git（graph.db.zst，LZ4 HC 压缩）
- 变化检测与 CRG detect_changes 功能重叠，白虎可交叉验证
- 0 LLM token 消耗——纯静态分析
- 协作团队: 共享 graph.db.zst 即可共享架构知识
- 替换工具时参照 `references/tool-replacement-cleanup-checklist.md` 逐项清理，避免残留
