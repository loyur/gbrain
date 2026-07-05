---
title: Memevo → gbrain 迁移清理步骤
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:15:50+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630131539aefa89db73d843e1]\"},\"request_id\":\"20260630131539aefa89db73d843e1\"}"}'
    latency_ms: 753.2
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 10881.92
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/memevo-to-gbrain-migration-steps.md
  workflow: wiki_manager.compile
created: '2026-04-28'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source:
- memory/gbrain_migration_post_cleanup.md
- memory/gbrain_vs_mem0_feasibility.md
tags:
- 记忆系统
- memevo
- gbrain
- 迁移
- 清理
- 运维
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Memevo → gbrain 迁移清理步骤

## 摘要

本文档记录了从 memevo（基于 mem0）记忆系统迁移至 gbrain 后的清理步骤。迁移决策基于 2026-04-25 的可行性研究，结论为 **PASS-WITH-NOTE**，强烈建议用 gbrain 替代 mem0。推荐使用 garrytan/gbrain（原版），因其更成熟、技能体系更完整（29 skills vs 5 skills），且已在 YC CEO 生产环境验证（17,888 pages）。迁移完成后需执行 cron 调整、配置清理、Wiki 调整、记忆文件调整及 Ontology 清理等操作。

## 关键信息

### 1. 迁移决策与版本选择

- **总体结论**：PASS-WITH-NOTE，强烈建议用 gbrain 替代 mem0。
- **候选版本对比**：
  - **garrytan/gbrain（原版）**：底层为 PGLite（Postgres WASM）+ SQLite 可选；规模证明为 17,888 pages（YC CEO 生产环境验证）；拥有 29 个完整技能包；具备自动关系提取（typed links），零 LLM 调用；召回机制为 FTS5 + 向量 + 图谱关系 + backlink，R@5 97.9%。
  - **imphillip/gbrain-openclaw（适配版）**：底层为 SQLite（bun:sqlite）；未见大规模部署证据；仅有 5 个基础技能；无内置图谱；召回机制为 FTS5 + 向量。
- **推荐版本**：garrytan/gbrain（原版）。

### 2. Memevo 模块替代方案

| memevo 模块 | gbrain 替代方案 | 可行性 |
|:---|:---|:---|
| mem0_ops.py（CLI 包装） | 直接废弃 → brain_put/brain_search 等 MCP 原生调用 | ✅ |
| fusion_write.py（HEARTBEAT queue） | brain_put 替代 mem0 写入；JSONL 队列可保留，终态改为 MCP | ✅ |
| fusion_recall.py（L1/L2/L3） | gbrain 原生混合搜索：L1（FTS5+向量）、L2（compiled truth）、L3（timeline） | ✅ 完美契合 |
| active_context.py | 会话上下文作为 timeline 维护，brain_search 动态加载 | ✅ |
| ontology_adapter.py（独立图谱） | gbrain 内置自动关系提取，零 LLM 调用 | ✅ 需迁移 |
| wiki 编译/索引 | gbrain brief + enrich 技能，后台自动提炼 | ✅ 完美契合 |

### 3. 清理清单

#### A. Cron 调整

| 旧 cron 任务 | 新状态 | 操作 |
|-----------|--------|------|
| `memevo-retry-pending` (0 9,21 * * *) | 废弃 | 删除（原 fusion_write.py retry，由 gbrain 接管） |
| `memevo promote to mem0` (30 17 * * 1-5) | 废弃 | 删除（无需再向 mem0 promote） |
| `memevo-consolidation-ontology-write` (0 22 * * 3,6) | 废弃 | 删除（无需单独写入 ontology） |
| wiki_compile 等编译维护任务 | 修改入口 | 数据源从 mem0/ontology → gbrain 检索接口 |
| 新增 | gbrain 维护 cron | 新增定时编译或归档任务（如 gbrain maintain） |

#### B. 配置清理

| 配置项 | 位置 | 操作 |
|--------|------|------|
| `MEM0_CONFIG_PATH` | .env | **移除**（mem0 已废弃） |
| `OPENAI_API_KEY` | .env | 视情况保留（仅用于 mem0 embedding 则移除） |
| `DEEPSEEK_*` | .env | 视 gbrain 需求保留或移除 |

#### C. Wiki 调整

| 项目 | 调整后 |
|------|--------|
| wiki_compile.py 数据源 | mem0 + ontology → gbrain MCP 接口或原生 API |
| compiled/ 目录 | 保留（最终知识制品呈现形式） |
| wiki recall 路径 | fusion_recall → gbrain memory search |
| wiki 编译 cron | 保持，仅修改数据源 |

#### D. 记忆文件调整

| 文件 | 调整内容 |
|------|---------|
| MEMORY.md §2（pending_fusion_write 路径） | 更新：记忆写入通过 gbrain brain_put 管理 |
| MEMORY.md §4A（知识闭环门禁） | 更新：结晶写入不再写入 JSONL，改为直接写入 gbrain |
| state/memevo/pending_fusion_write.jsonl | **废弃**（不再需要独立队列） |
| memory/fusion_recall_brief.md | 调整：短期联想/长期记忆改为从 gbrain 获取 |

#### E. Ontology 清理

| 文件/任务 | 操作 |
|-----------|------|
| ontology_adapter.py | **精简废弃**（gbrain 内置自动关系提取） |
| scripts/.../verify_memevo_jobs.py（ontology-write） | 清理其调用 |
| fusion_write.py / fusion_recall.py 内 ontology 逻辑 | 张良正在清理 |
| extractor.py 中本体抽取逻辑 | 视 gbrain 需求决定 |

### 4. 前期决策记录：mem0 v2.0.0 升级评估

在决定迁移到 gbrain 之前，曾评估 mem0 v2.0.0 升级可行性，结论为暂缓升级，转向 gbrain。

| 维度 | 结论 |
|------|------|
| 代码兼容风险 | **极低** — CLI 包装器 `mem0_ops.py` 完美隔离了所有 v2 Breaking Changes |
| 架构冲突风险 | **较高** — v2 内置混合搜索 + 自动实体链接，与 memevo 的 L1/L2/L3 融合召回体系冲突 |
| 胜率 | 20.0% — mem0 v2 新增的单次提取算法 (ADD-only) 虽减少 LLM 调用，但不值得承受架构冲突 |
| 最终建议 | **暂缓升级**，转向 gbrain 替代（gbrain 的 compiled truth 机制比 mem0 的演进方向更对齐 memevo 架构） |

**关键冲突点**：mem0 v2 内置的混合检索和实体链接与 memevo 上游编排层（fusion_recall 的 L1/L2/L3 分层召回）重叠，可能造成 `semantic_score` 无征兆漂移。

### 5. 执行顺序与建议迁移路线

**执行顺序**：
1. 等张良迁移完成（fusion_write/fusion_recall → gbrain）
2. 更新 MEMORY.md（pending_fusion_write 相关条目）
3. 清理 cron（删除 memevo-retry-pending、promote、ontology-write）
4. 清理 .env（移除 MEM0_CONFIG_PATH 等）
5. 调整 wiki 数据源（wiki_compile.py 指向 gbrain）
6. 废弃 pending_fusion_write.jsonl
7. 精简/废弃 ontology_adapter.py
8. 新增 gbrain 维护 cron

**建议迁移路线**：
- **P0**（至今已完成）：安装 garrytan/gbrain，建立 brain.db，配置 MCP
- **P1**：memevo 写入流改为 brain_put，废弃 mem0_ops.py
- **P2**：fusion_recall 改为 gbrain 混合搜索，迁移 ontology_adapter
- **P3**：关闭 mem0.ai 服务，完全迁移到 gbrain

## 来源锚点

- [S1] `macraw/ai/memory-system/memevo-to-gbrain-migration-steps` (Memevo → gbrain 迁移清理步骤) — `macraw/ai/memory-system/memevo-to-gbrain-migration-steps.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 时间线

### 自动提取时间线

- 2026-04-02 — ## 前期决策记录：mem0 v2.0.0 升级评估（2026-04-25）（来源：[S1] `macraw/ai/memory-system/memevo-to-gbrain-migration-steps` (Memevo → gbrain 迁移清理步骤)）
- 2026-04-02 — ## 总体结论（Feasibility Study 2026-04-25）（来源：[S1] `macraw/ai/memory-system/memevo-to-gbrain-migration-steps` (Memevo → gbrain 迁移清理步骤)）
- 2026-04-02 — > 基于 2026-04-25 的 gbrain 迁移后清理研究。在 mem0→gbrain 迁移完成后需要执行的调整操作。（来源：[S1] `macraw/ai/memory-system/memevo-to-gbrain-migration-steps` (Memevo → gbrain 迁移清理步骤)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

