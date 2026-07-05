---
title: "knowledge memevo forget strategy"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:54:08+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25177.87,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          7995.42, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-memevo-forget-strategy.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-memevo-forget-strategy"
ingestedAt: "2026-04-23 01:04:28.938000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-memevo-forget-strategy.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:04:28.938000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge memevo forget strategy

## 摘要

本文档系统梳理了 memevo 长期记忆治理层的遗忘策略与冲突检测机制。记忆生命周期遵循“Raw → Dreaming → Distillation → Long-term (mem0/ontology)”的分层递进路径；遗忘操作限定在 mem0/ontology 层面，原始 `memory/*.md` 不可删除。冲突检测由 `conflict_checker.py` 实现，通过硬规则关键词匹配对 mem0 事实执行宪法级审计，命中冲突时执行降权或过滤，并生成结构化冲突报告。

## 关键信息

### 一、记忆生命周期总览

memevo 记忆架构分为五层，每层职责明确、边界清晰：

1. **Raw Sources**（`memory/*.md`、`wiki/ai/raw/`）：原始事实账本，日常记录、调研过程、会话记录均先落账于此层。Raw 是不可删除的事实基座。
2. **Dreaming**（`.dreams/*`）：短期联想与候选 staging 层，基于 Raw 片段做短期 recall，输出“最近哪些片段被反复想到”的热度信号。Dreaming 不直写 mem0/ontology。
3. **Fusion Long-term Write**（`pending_fusion_write.jsonl` → `mem0 + ontology`）：经过 enqueue 统一候选入口，双写至语义长期层（mem0）和结构化长期层（ontology）。只有双写均成功才算 `completed`。
4. **Compiled Wiki**（`wiki/ai/compiled/`）：编译后的知识制品层，可浏览、可审校、可导航。
5. **MEMORY.md**：全局长期规则层，仅保留跨会话、跨任务、长期稳定的高层共识。

遗忘操作只作用于 mem0/ontology 两层；`.dreams/*` 视为可重建缓存；`memory/*.md` 原始来源永不删除。

### 二、遗忘策略与修剪标准

遗忘（prune）候选须同时满足以下五项前提条件：

| 序号 | 条件 | 说明 |
|------|------|------|
| 1 | 年龄足够旧 | 超过合理保留周期的记忆条目 |
| 2 | recall 频率长期低 | Dreaming 热度信号显示长期未被召回 |
| 3 | 已被高层覆盖 | 更高层的 summary/wiki/ontology 已包含等价信息 |
| 4 | 原始来源可追溯 | 对应的 `memory/*.md` 或知识文档仍存在 |
| 5 | 非关键记忆 | 不是用户偏好、系统规则、关键制度、交易铁律 |

**不可遗忘的内容类型**：
- 用户长期偏好与红线规则
- 系统架构级约束（如“卧龙绝不亲自执行”）
- 交易纪律与资金安全规则
- 已验证的稳定工作流 SOP
- 角色分工铁律

**遗忘操作命令**：
```bash
.venv/bin/python scripts/memory_consolidation/memory_orchestrator.py prune --dry-run
```

**核心原则**：Dreaming 提供热度信号，但不能单独决定删除。遗忘决策须综合考虑年龄、热度、覆盖关系和可追溯性。

### 三、冲突检测机制

`conflict_checker.py` 是 fusion_recall 和 wiki_compile 共享的硬规则冲突检测器。

**硬规则标记词**：`绝不`、`必须`、`铁律`、`严禁`、`禁止`、`只允许`、`不可`、`务必`

**检测流程**：
1. `load_memory_rules()` 扫描 `MEMORY.md`，提取含硬规则标记的行，生成规则条目（含 rule_id、line_no、text、tokens）
2. 对每条待检事实，通过 `_evaluate_rule_conflict()` 逐规则计算冲突严重度（severity 0~1.0）
3. 基于规则文本与事实文本的 token 重叠度、特定模式匹配（如 SSH 端口规则），输出冲突评分与原因

**严重度分级与处置策略**：

| 严重度 | 处置 | 说明 |
|--------|------|------|
| ≥ 0.9 | **过滤（filtered）** | 事实直接被移除，不出现在召回结果中 |
| 0.1 ~ 0.9 | **降权（downranked）** | 事实保留但分数乘以 `(1 - severity)` 惩罚系数 |
| 0.0 | **通过** | 无冲突，正常返回 |

**冲突报告输出**：命中冲突时自动写入 `state/memevo/procedure_evolution_conflict_<timestamp>.json`，并追加到 `state/memevo/conflict_reports.jsonl` 索引。

### 四、冲突解决 Playbook

1. **冲突发现**：wiki_compile 或 fusion_recall 阶段自动触发 conflict_checker
2. **报告审查**：检查 `state/memevo/conflict_reports.jsonl` 中的冲突条目
3. **根因判断**：
   - 若 mem0 事实与 MEMORY.md 硬规则矛盾 → 事实错误，需从 mem0 中清除或修正
   - 若 MEMORY.md 规则过时 → 提升为 MEMORY.md 修订提案，经主公确认后更新
   - 若双方均需调整 → 标记为 `procedure_evolution`，走治理流程
4. **执行修正**：通过 `fusion_write` 的幂等机制重新写入正确事实
5. **验证闭环**：再次运行 conflict_checker 确认冲突已消除

## 来源锚点

- [S1] `macraw/ai/knowledge-memevo-forget-strategy` (knowledge memevo forget strategy) — `macraw/ai/knowledge-memevo-forget-strategy.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-memevo-forget-strategy` (knowledge memevo forget strategy)）
- 2026-04-01 — provenance: wiki-gap-fill-2026-04-18（来源：[S1] `macraw/ai/knowledge-memevo-forget-strategy` (knowledge memevo forget strategy)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-memevo-forget-strategy` (knowledge memevo forget strategy)）
- 2026-04-02 — Updated: 2026-04-23T01:04:28.938Z（来源：[S1] `macraw/ai/knowledge-memevo-forget-strategy` (knowledge memevo forget strategy)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
