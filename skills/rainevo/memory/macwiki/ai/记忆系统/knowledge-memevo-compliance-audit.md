---
title: "knowledge memevo compliance audit"
type: "compiled"
domain: "ai"
category: "记忆系统"
sources: []
provenance: {"compiled_at": "2026-06-30T05:12:30+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [], "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-memevo-compliance-audit.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-memevo-compliance-audit"
ingestedAt: "2026-04-23 01:04:22.312000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-memevo-compliance-audit.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:04:22.312000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge memevo compliance audit

## 摘要

memevo 长期记忆治理层建立了完整的合规与审计体系，确保每条写入 mem0/ontology 的原子记忆都可追溯、可验证、可审计。核心审计日志为 `processed_fusion_write.jsonl`，记录每次双写操作的完整元数据与执行结果。合规要求涵盖隐私保护（密钥/token/PII 禁入长期层）、来源可追溯（必填 metadata）、幂等性保证（去重 key 机制）以及完整性策略（双写语义约束）。wiki_lint 提供静态检查能力，conflict_checker 提供运行时宪法审计。

## 关键信息

### 一、合规原则

**1. 隐私与安全红线**
- 密钥、token、密码等敏感信息**禁止**写入 mem0/ontology
- PII（个人身份信息）不得进入长期记忆层
- 系统通过 `openclaw.json` security profiles 配置工具级安全策略
- 涉及实盘交易、资金操作的记忆条目需标注风险等级

**2. 来源可追溯原则**
每条进入长期层的原子记忆必须携带完整的 provenance 元数据，确保"从哪来、谁写入、何时写入"三要素可查。

**3. 幂等性保证**
- 幂等 key 固定为 `source_memory_id + normalized_content_hash`
- 同一条候选重复执行不产生重复长期记忆
- 并发运行通过 processing lock / lease 避免双重消费

**4. 单轨队列原则**
- `state/memevo/pending_fusion_write.jsonl` 是唯一 canonical pending queue
- SQLite（`memory/fusion_outbox.sqlite`）仅作审计存储，禁止作为第二条 pending/retry 通道
- 所有 retry/batch/补偿操作必须基于 JSONL canonical queue

### 二、审计性标准（Required Metadata Schema）

每条 fusion_write 条目必须包含以下元数据字段：

**必填字段**：

| 字段 | 类型 | 说明 |
|------|------|------|
| `source_memory_id` | string | 来源唯一标识（如 `audit:2026-04-09:xxx`） |
| `source_file` | string | 原始来源文件路径 |
| `source_type` | string | 来源类型（session_summary/promote/synthesis_plan 等） |
| `created_at` | string | 创建时间（ISO 8601） |
| `idempotency_key` | string | 幂等去重键（SHA-256 哈希） |
| `user_id` | string | 用户标识（默认 `shared`） |

**推荐字段**：

| 字段 | 类型 | 说明 |
|------|------|------|
| `routing_tags` | list | 路由标签（便于分类检索） |
| `agent_id` | string | 写入 agent 标识 |
| `domain` | string | 所属领域（ai/finance/shared） |

### 三、审计工作流

**1. 审计日志结构**

`state/memevo/processed_fusion_write.jsonl` 是核心审计日志，每行记录一次 fusion_write 操作的完整结果：

```json
{
  "entry": { "text": "...", "source_memory_id": "...", "source_file": "...", "source_type": "...", "user_id": "shared" },
  "mem0_ok": true,
  "ontology_ok": true,
  "overall_status": "completed",
  "result": { "ok": true, "dual_write_status": "both_success", "overall_status": "completed", "idempotency_key": "...", "failure_reasons": null },
  "processed_at": "2026-04-12T19:02:55+00:00",
  "idempotency_key": "...",
  "source_memory_id": "..."
}
```

**2. 处理状态语义**

| overall_status | 含义 | 后续动作 |
|----------------|------|----------|
| `completed` | mem0 与 ontology 双写均成功 | 归档，无后续 |
| `pending` | 待处理或部分失败可补偿 | 进入 retry 队列 |
| `degraded` | 部分成功但非完整闭环 | 人工审查或补偿重试 |
| `failed` | 确认不可恢复（超限重试） | 记录失败归因，人工介入 |

**3. 双写成功语义（严格约束）**
- `mem0_ok && ontology_ok` → `overall_status = completed`
- 任一失败但仍可补偿 → `overall_status = pending` 或 `degraded`
- 确认不可恢复 → `overall_status = failed`
- **禁止**把"任一成功"当成整体成功
- **禁止**只写进一端却标记 `completed`

**4. 审计查询示例**

```bash
cat state/memevo/processed_fusion_write.jsonl | python3 -c "
import json, sys
for line in sys.stdin:
    r = json.loads(line)
    if r.get('overall_status') == 'failed':
        print(r['source_memory_id'], r['result'].get('failure_reasons'))
"
```

### 四、完整性与策略执行

**1. wiki_lint 静态检查**
- 检查 wiki 页面 frontmatter 是否满足冻结 schema（title/type/domain/sources/provenance/created/updated/status/confidence/generated_by）
- 检查是否存在旁路写入路径（绕过 canonical queue 直接写 mem0/ontology 的脚本调用）
- `--strict` 模式下无 queue 存在则直接 exit 1

**2. conflict_checker 宪法审计**
- wiki_compile 阶段自动调用，将 MEMORY.md 硬规则与 mem0 事实做冲突审计
- 命中冲突时写入 `state/memevo/procedure_evolution_conflict_*.json`
- severity ≥ 0.9 的事实直接过滤，0.1~0.9 降权处理

**3. promotion_gate 规则晋升**
- `fusion_write` 为高热度且跨会话稳定的事实打上 `promotion_gate` / `promotion_suggestion`
- 默认门槛：召回热度 ≥ 0.8，稳定期跨 ≥ 3 个不同 session
- 判断接口：`scripts/memory_consolidation/promotion_gate.py::should_promote_to_memory(fact_id)`

**4. 禁止旁路写入**
- 所有写往 mem0/ontology 的长期记忆必须经过 `pending_fusion_write.jsonl` 队列
- `mem0_sync.py` 等直接写入脚本在 `--strict` 模式下若无 queue 存在则直接 exit 1
- 未经过 queue 的直接写入视为违规，发现即整改

## 来源锚点

- [S1] `macraw/ai/knowledge-memevo-compliance-audit` (knowledge memevo compliance audit) — `macraw/ai/knowledge-memevo-compliance-audit.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 时间线

### 自动提取时间线

- 2026-04-01 — "processed_at": "2026-04-12T19:02:55+00:00",（来源：[S1] `macraw/ai/knowledge-memevo-compliance-audit` (knowledge memevo compliance audit)）
- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-memevo-compliance-audit` (knowledge memevo compliance audit)）
- 2026-04-01 — provenance: wiki-gap-fill-2026-04-18（来源：[S1] `macraw/ai/knowledge-memevo-compliance-audit` (knowledge memevo compliance audit)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-memevo-compliance-audit` (knowledge memevo compliance audit)）
- 2026-04-02 — Updated: 2026-04-23T01:04:22.312Z（来源：[S1] `macraw/ai/knowledge-memevo-compliance-audit` (knowledge memevo compliance audit)）
- 2026-04-09 — `source_memory_id` | string | 来源唯一标识（如 `audit:2026-04-09:xxx`）（来源：[S1] `macraw/ai/knowledge-memevo-compliance-audit` (knowledge memevo compliance audit)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
