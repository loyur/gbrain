# codebase-memory-mcp 融入 Hermes 日常工作流程 — 可落地方案

> 编写：2026-07-07 大象研究
> 基于：`~/.hermes` 已索引验证（73,567 节点 / 146,534 边）| codebase-memory-mcp v0.8.1

---

## 0. 现状评估

| 维度 | 状态 |
|------|------|
| 二进制 | ✅ 已安装 `~/.local/bin/codebase-memory-mcp` v0.8.1 |
| 主 config.yaml MCP | ✅ 已配（当前会话可见） |
| 白虎 profile | ✅ 已配 |
| 青龙 profile | ❌ 未配 |
| 朱雀 profile | ❌ 未配 |
| 玄武 profile | ❌ 未配 |
| `~/.hermes` 索引 | ✅ 已建（moderate 模式，73K 节点，146K 边） |
| 索引成本 | 秒级，~80MB 内存/实例 |
| 已有 skill | ✅ `devops/codebase-memory-mcp`（含完整接入方案） |
| 已有 code-intelligence skill | ✅ 含决策矩阵和角色映射 |
| **rules 层融入** | ❌ 从未修改过 roles.md/routing.md/AGENTS.md |
| **实际工作流使用** | ❌ 配置了但未被角色主动使用 |

**核心问题**：工具已装、skill 已写、配置已做，但 rules 层从未指引角色在什么场景用什么工具——导致 CRG 索引建立仍需手动读文件完成。

---

## 1. 索引策略

### 1.1 索引什么

| 目录 | 应索引? | 理由 |
|------|---------|------|
| `~/.hermes/skills/` | ✅ 自动包含（code 子目录） | 核心 Python/TS 代码库 |
| `~/.hermes/scripts/` | ✅ 自动包含 | 317 个脚本文件 |
| `~/.hermes/rules/` | ✅ 自动包含 | 15 个规则文件（markdown） |
| `~/.hermes/AGENTS.md` 等 | ✅ 自动包含 | 4 个入口文件 |
| `~/.hermes/profiles/*/` | ✅ 自动包含 | 各 profile 的 config/SOUL |
| `~/.hermes/cron/` | ✅ 自动包含 | cron 配置 |
| `~/.hermes/skills/rainevo/` | ✅ 自动包含（代码部分） | Rainevo 核心代码 |
| `~/.hermes/skills/rainevo/memory/` | ❌ 被排除（非代码数据） | ~9GB wiki 内容，非代码 |
| `~/.hermes/incidents/` | ❌ 被排除（历史资料） | 非活跃代码 |
| `~/.hermes/venvs/` | ❌ 被排除 | runtime 环境 |
| 其他 repos（如 Hermes 源码） | ⏳ 按需 | 派工前若需要可即时索引 |

### 1.2 索引模式选择

| 模式 | 时机 | 理由 |
|------|------|------|
| **moderate**（推荐默认） | 首次索引 + git commit 后有变更时 | 过滤非代码文件 + 含语义相似性，~7s 完成 |
| **fast** | 临时/一次性索引 | 无相似性/semantic edges，更快 |
| **full** | 深度分析前（如死代码检测） | 全部文件 + 语义边，更完整 |
| **cross-repo-intelligence** | 多仓库跨服务分析时 | 需先索引各仓库 |

### 1.3 索引刷新策略

| 策略 | 适用 | 操作 |
|------|------|------|
| **按需手动**（推荐） | 日常使用 | 派工前/研究前/审查前，agent 自行 `index_repository` 或直接查已有索引 |
| **git hook auto-refresh** | 代码结构频繁变更时 | 暂不实施。~/.hermes 的代码变化频率低 |
| **cron 定期** | 不需要 | 代码库变化不频繁，按需即可 |

**特别推荐**：首次索引后，graph.db.zst 可提交到 git，团队增量 pull 即可复现（`persistence: true`）。

### 1.4 索引成本实证

| 项 | 实测 |
|----|------|
| `~/.hermes` 索引耗时 | ~2-5s（moderate 模式） |
| 节点数 | 73,567 |
| 边数 | 146,534 |
| 查询耗时 | <1ms 图搜索，~100-700ms search_code |
| 内存 | ~80MB / 实例，多 profile < 400MB |

---

## 2. 受益场景分析（按收益降序）

### 🥇 场景 1：朱雀审查/根因分析（最大收益）

**当前痛**：朱雀审查 8 个编译管道文件时走 read_file + search_files + 手动读取，30+ 文件逐个看
**接入后**：
1. `trace_path(function_name, depth=4)` → 秒级获得跨模块调用链（朱雀常用）
2. `search_code(pattern)` → 图增强 grep，秒级找到所有引用处
3. `get_code_snippet(qualified_name)` → 直接读取精确符号源码（替代 read_file 猜行号）
4. `query_graph` → Cypher 查询复杂调用模式、死代码

**预计收益**：审查时间从 15-30min 降至 2-5min，减少 80%+ 手动读文件

### 🥈 场景 2：大象派工前路由判定

**当前痛**：大象需读 README/rules/hermes_layout_policy.md 了解模块结构才能写 brief
**接入后**：
1. `get_architecture(project)` → 即时获得包/入口/路由/社区结构
2. `search_graph(query="target_module")` → 找目标模块的关键符号
3. 工具已配但从未主动使用

**预计收益**：派工前准备从 2-3min 降至 10s，提高难度判定准确率

### 🥉 场景 3：青龙执行前代码理解

**当前痛**：青龙拿到 brief 后全靠 LLM 理解代码结构，可能幻觉
**接入后**：
1. `trace_path` → 精确查调用链，消除幻觉
2. `detect_changes(project, scope="working")` → 快速影响预览
3. `search_graph` → 精确找引用

**预计收益**：执行角色减少幻觉，越界 commit 减少

### 场景 4：白虎审查交叉验证

**当前痛**：CRG review_gate 是单引擎，假阳性/假阴性无交叉验证
**接入后**：`detect_changes` 在审查前做快速预览，审查后与 CRG 结果交叉验证

**预计收益**：CRG 假阳性识别率提升，减少手动 override 次数

### 场景 5：玄武文档辅助

**当前痛**：玄武编译 wiki 时不分析代码结构，依赖 read_file
**接入后**（按需）：`get_architecture` 用于架构文档，`search_graph` 用于代码关系分析

**预计收益**：Wiki 文档中代码引用更准确，但改善有限（wiki 主要面向业务知识）

---

## 3. 角色融入方案（rules 修改建议）

### 3.1 rules/routing.md 修改

在「语义路由」表后新增「代码理解工具选择」段：

> **代码理解工具选择**：派工前/执行前/审查前/研究前，按 `skills/software-development/code-intelligence` 的决策矩阵选择正确工具：
> - 探索陌生代码库架构 → **codebase-memory-mcp** `get_architecture`
> - 追踪函数调用链/数据流 → **codebase-memory-mcp** `trace_path`（已索引项目）或 **Rainevo** `code_callers`（无索引）
> - 快速影响预览/变化检测 → **codebase-memory-mcp** `detect_changes`
> - 审查门禁结构化审查 → **CRG**（review_gate 链路不碰）
> - 精确符号定义 → **Rainevo** `code_def` 或 **codebase-memory-mcp** `get_code_snippet`
> - 死代码检测 → **codebase-memory-mcp** `query_graph`
> - 跨服务 HTTP 路由分析 → **codebase-memory-mcp** `search_graph`

### 3.2 rules/roles.md 修改

各角色职责段增加「代码理解」小节：

**朱雀** 可做段增加：「研究/审查时可调用 codebase-memory-mcp `trace_path`/`get_architecture` 等工具做代码理解，减少手动读文件」
**青龙** 可做段增加：「执行前可调用 codebase-memory-mcp `trace_path`/`detect_changes` 精确查调用链和影响范围」
**白虎** 审查段增加：「审查前可用 codebase-memory-mcp `detect_changes` 做快速影响预览，审查结果可与其交叉验证」

### 3.3 AGENTS.md 修改

「按需读取」表新增一行：

| 需要 | 读取 |
|---|---|
| 代码理解工具选择 | `skills/software-development/code-intelligence/SKILL.md` |
| CodeBase Memory 用法 | `skills/devops/codebase-memory-mcp/SKILL.md` |

### 3.4 hermes-routing-brain skill 修改

「派工前代码理解」段从「可选」升级为「L3 困难任务推荐」级别——当派工目标模块大象不熟悉或跨模块时，必先用 `get_architecture` 了解结构后再写 brief。

在 Brief 模板的 permitted/forbidden files 字段后加备注：
> **派工前推荐**：对不熟悉的模块，用 codebase-memory-mcp `get_architecture(project)` 快速了解结构后再写派工路径。

---

## 4. 实施步骤

### Step 1（立即）：rules 层落地
- 修改 `rules/routing.md` 加入代码理解工具选择段
- 修改 `rules/roles.md` 各角色职责代码理解小节
- 修改 `AGENTS.md` 按需读取表
- 修改 hermes-routing-brain skill 升级派工前代码理解

### Step 2（立即）：配置青龙/朱雀 profile
- 青龙 profile: `hermes config set mcp_servers.codebase-memory.command "/Users/loyuruan/.local/bin/codebase-memory-mcp"`
- 朱雀 profile: 同上
- 验证：各 profile 新会话加载后 `mcp_codebase_memory_list_projects` 可见已索引项目

### Step 3（本周）：朱雀审查流程示范
- 选一个典型审查任务（如`wiki_manager` 编译管道审查），朱雀先跑 `trace_path` → `get_code_snippet` → `search_code` 再做结论
- 对比时间：手动读文件 vs codebase-memory 辅助
- 结果写入 skill pitfall

### Step 4（本周）：大象派工前示范
- 大象接手非典型派工前，先用 `get_architecture` 了解模块结构
- 将派工准确度观察记录下来

### Step 5（后续）：更新 code-intelligence skill
- 确保 skill 的「角色映射」段与 rules 修改同步
- 增加更多实测查询示例

---

## 5. 实施成本与风险

### 成本

| 项 | 估算 |
|----|------|
| rules 修改（3 文件 + 1 skill） | ~20min |
| 青龙/朱雀 profile 配置 | ~5min/个 |
| 审查流程示范 | 第一轮 +50% 时间，后续 -80% |
| 内存（4 个 profile 各一个实例） | ~320MB（C 二进制，可接受） |
| 首次索引 | 已做完（秒级）|

### 风险

| 风险 | 等级 | 缓解 |
|------|------|------|
| 索引导出的 `~/.hermes` 不包含所有文件（skills 被过滤） | 低 | moderate 模式自动过滤非代码文件，代码部分全覆盖 |
| 多 profile 各启动一个 MCP 实例 | 低 | C 二进制 ~80MB/实例，4 个 < 400MB |
| 工具与 Rainevo code_callers 功能混淆 | 中 | code-intelligence skill 已有明确分工矩阵 |
| 与 CRG review_gate 审查链路冲突 | 低 | review_gate 不碰，codebase-memory 只做审查前/后辅助 |
| 哪吒轮：代码变更后索引过期 | 低 | 按需重新索引即可（秒级），不需要 cron |

### Fallback

| 失败模式 | fallback |
|----------|----------|
| 工具调用出错 | 回退到 grep + read_file 传统方式 |
| 索引失败（大文件等） | 略过该文件，不影响其他 |
| 查询无结果 | 降级到 `search_files`（grep） |
| MCP 不可用 | 走 Rainevo code_callers/code_def |
| 连续 3 次失败 | 停止重试，升级朱雀评估 |

---

## 6. 总结

**结论：codebase-memory-mcp 值得全面融入 Hermes 日常工作流程。**

### 核心理由

1. **已满足所有前提**：二进制已装、MCP 已配、索引已建、skill 已有、实测通过
2. **0 token 成本**：所有代码理解操作不消耗 LLM token，可以自由使用
3. **秒级响应**：73K 节点索引 ~2-5s，查询 <1ms
4. **最大的受益者是朱雀**（审查/根因/研究）和大象（派工前决策）——刚好是 Hermes 系统里最需要代码理解的角色
5. **rules 层融入是最后一公里**：工具和文档已完备，只差 rules 文件的指引让各角色知道"什么场景用什么工具"

### 待办事项清单

```
[ ] Step 1: rules/routing.md 加入代码理解工具选择段
[ ] Step 1: rules/roles.md 各角色职责增加代码理解小节
[ ] Step 1: AGENTS.md 按需读取表新增 codebase-memory 行
[ ] Step 1: hermes-routing-brain skill 升级派工前代码理解
[ ] Step 2: 青龙 profile 配置 codebase-memory MCP
[ ] Step 2: 朱雀 profile 配置 codebase-memory MCP
[ ] Step 3: 朱雀示范审查流程使用 trace_path
[ ] Step 4: 大象示范派工前使用 get_architecture
[ ] Step 5: 更新 code-intelligence skill
```
