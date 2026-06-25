# codebase-memory-mcp vs Understand-Anything — 详细对比

> 研究日期：2026-06-25 | 环境：Hermes default profile, macOS

---

## 能力矩阵

| 维度 | codebase-memory-mcp | Understand-Anything |
|------|-------------------|-------------------|
| **核心定位** | 纯 C MCP 知识图谱服务器 | pnpm 插件 + slash skills |
| **语言覆盖** | 158 语言 (vendored tree-sitter) + Hybrid LSP/类型解析 | web-tree-sitter (WASM) |
| **性能** | Linux 内核 28M LOC 全索引 3min，查询 <1ms | 依赖 LLM，首次慢 |
| **存储** | SQLite (LZ4 HC 压缩，可提交 git) | `.understand-anything/knowledge-graph.json` |
| **查询类型** | 14 MCP 工具 | 8 slash skills |
| **LLM 依赖** | ❌ 纯静态分析 + bundled 向量嵌入 | ✅ 多 agent pipeline |
| **Token 效率** | 99.2% 减少 (~3,400 vs ~412,000) | 首次消耗大 |
| **可视化** | 可选 3D 图 UI (port 9749) | React 仪表盘 |
| **跨仓库** | ✅ 多仓库 + cross-repo edges | ❌ 单仓库/次 |
| **Docker/K8s** | ✅ 索引 Dockerfiles, K8s manifests | ❌ |
| **ADR 管理** | ✅ manage_adr | ❌ |
| **死代码检测** | ✅ degree-based 过滤 | ❌ |
| **近克隆检测** | ✅ MinHash | ❌ |
| **语义搜索** | ✅ bundled nomic-embed-code (40K, 768d int8) | ✅ LLM-based |
| **HTTP/跨服务** | ✅ 6 framework extractors + confidence scoring | ❌ |
| **Onboarding/领域提取** | ❌ | ✅ 独占 |

## 集成难度

| 维度 | codebase-memory-mcp | Understand-Anything |
|------|-------------------|-------------------|
| **Hermes MCP 原生** | ✅ | ❌ |
| **安装** | 单二进制，curl\|bash | pnpm monorepo，Node.js ≥22 |
| **配置** | 一行 config.yaml | pnpm build + plugin 激活 |
| **维护** | `codebase-memory-mcp update` | pnpm 更新 + Node 依赖维护 |

## 当前系统状态

| 项目 | codebase-memory-mcp | Understand-Anything |
|------|-------------------|-------------------|
| 是否已安装 | ✅ (v0.8.1, ~/.local/bin) | ❌ (已物理删除) |
| 是否激活 | ✅ (config.yaml MCP 注册) | ❌ (已清理) |
| 安装指令 | `curl ... \| bash` → 已运行 | 已删除（仓库、skill、cron、registry 全量清理） |

## 对 Hermes 系统价值（1-5 分）

| 标准 | codebase-memory-mcp | Understand-Anything |
|------|:------------------:|:------------------:|
| 集成易度 | ⭐⭐⭐⭐⭐ | ⭐⭐ |
| 性能 | ⭐⭐⭐⭐⭐ | ⭐⭐ |
| 功能完整性 | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ |
| 与现有栈互补 | ⭐⭐⭐⭐ | ⭐⭐ |
| 社区活跃 | ⭐⭐⭐⭐⭐ (14.4k⭐) | ⭐⭐⭐⭐⭐ (67.7k⭐，但 OpenClaw 生态) |
| 安全/可靠性 | ⭐⭐⭐⭐⭐ (SLSA L3, Sigstore) | ⭐⭐ |
| **总分** | **29/30** | **16/30** |

## 与既有工具重叠

| 功能 | CRG | CodeGraph | codebase-memory | UnderstandAnything |
|---|---|---|---|---|
| 符号搜索/调用图 | ✅ | ✅ | ✅ (更快) | ✅ |
| 语义搜索 | ✅* | ❌ | ✅ (bundled) | ✅ |
| 架构概览 | ✅ | ❌ | ✅ | ✅ (dashboard) |
| 变化/影响分析 | ✅ | ❌ | ✅ | ✅ |
| 死代码检测 | ❌ | ❌ | ✅ | ❌ |
| 跨服务 HTTP | ❌ | ❌ | ✅ | ❌ |
| ADR 管理 | ❌ | ❌ | ✅ | ❌ |
| 社区检测 | ✅ | ❌ | ✅ (Louvain) | ❌ |
| Wiki 生成 | ✅ | ❌ | ❌ | ✅ |
| Onboarding | ❌ | ❌ | ❌ | ✅ (独占) |
| 业务领域提取 | ❌ | ❌ | ❌ | ✅ (独占) |

*CRG 需要额外安装 sentence-transformers。

## 推荐结论

**安装 codebase-memory-mcp 作为主要代码理解工具**，保留 CRG 专用于 review gate 流程，Understand-Anything 继续暂停。
