# Rainevo Crystallize 完整 Pipeline 文档

> 2026-06-16 实战总结。覆盖 `cli crystallize` → `auto_confirm` → `retry_pending` 三步流程、CLAIM-CONFIRM 状态机、fusion 管道缺调度的诊断与修复方案。

## 1. 完整 Pipeline（三步）

```text
执行角色完成任务
    │
    ▼
[Step 1] python3 -m skills.rainevo.cli crystallize --task "..." --verdict pass \
         --conclusions "..." --domain <process|infra|supremeformless>
    │
    │   写入：~/.hermes/state/rainevo/pending_fusion_write.jsonl (status=claim)
    │
    ▼
[Step 2] python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py auto_confirm
    │
    │   纯本地校验（无 LLM 成本）：claim → confirmed
    │   - 校验失败 → rejected
    │   - 校验通过 → confirmed
    │
    ▼
[Step 3] python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py retry_pending
    │
    │   实际融合写入：confirmed → completed
    │   - 写入：~/.hermes/state/rainevo/processed_fusion_write.jsonl
    │
    ▼
[完成] Rainevo memory 已有该 atom → 可被 recall 召回
```

## 2. CLI 命令完整参考

### 2.1 `crystallize`（写 pending）

```bash
python3 -m skills.rainevo.cli crystallize \
  --task "清理 ~/hermes-agent/ 4 个违规 cron commits" \
  --verdict pass \
  --conclusions "1) [pattern] ...  2) [pitfall] ...  3) [boundary] ..." \
  --domain infra \
  --task-id "optional-task-id" \
  --trajectory-file /tmp/optional.json
```

参数：

| 参数 | 必填 | 说明 |
|---|---|---|
| `--task` | ✅ | 任务描述（一句话） |
| `--verdict` | ✅ | `pass`（完全闭环）/ `pass-with-note`（失败/阻塞/未完全闭环） |
| `--conclusions` | ✅ | 最多 5 条原子结论，每条带标签如 `[pattern]` / `[pitfall]` / `[boundary]` |
| `--domain` | ✅ | `supremeformless`（交易/选股/回测）/ `process`（流程/pitfall/方案）/ `infra`（基础设施/路径/cron） |
| `--task-id` | ❌ | 可选 task ID（用于 trajectory 关联） |
| `--trajectory-file` | ❌ | 可选 trajectory JSON 文件（用于 distill 建议） |

### 2.2 `auto_confirm`（本地升级 claim → confirmed）

```bash
python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py auto_confirm
```

**特性**：
- 纯本地校验，**无 LLM 成本**
- 一次性处理所有 status=claim 的 pending entries
- 校验失败 → 标记 `rejected`
- 校验通过 → 升级为 `confirmed`，添加 `auto-confirmed` review note

### 2.3 `retry_pending`（融合 confirmed → processed）

```bash
python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py retry_pending
```

**特性**：
- 处理 status=confirmed 的 pending entries
- 实际写入 Rainevo memory（可能调 LLM）
- 失败时 retry_count 累加，max_retries=3（可调）
- status=awaiting_confirmation → still_pending（不处理，等下次）

### 2.4 `status`（队列状态检查）

```bash
python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py status
```

输出示例：

```
Pending queue (/Users/loyuran/.hermes/state/rainevo/pending_fusion_write.jsonl):
  Entries: 8
  Retry counts: min=0, max=0, avg=0.0

Processed queue (/Users/loyuran/.hermes/state/rainevo/processed_fusion_write.jsonl):
  Unique keys tracked: 1584
  Format: 0 old (pre-P0), 1118 new (P0-4 with metadata)

SQLite archive (/Users/loyuran/.hermes/memory/fusion_outbox.sqlite):
  Exists: False
  Note: SQLite is DEPRECATED for pending; only used as archive
```

## 3. CLAIM-CONFIRM 状态机

```text
┌─────────┐  auto_confirm 通过   ┌──────────┐  retry_pending 完成  ┌───────────┐
│  claim  │ ───────────────────▶ │ confirmed│ ───────────────────▶ │ completed │
└─────────┘                      └──────────┘                      └───────────┘
     │                                  │
     │ auto_confirm 失败                 │ retry_pending 失败
     ▼                                  ▼
┌──────────┐                       ┌──────────────┐
│ rejected │                       │ still_pending│
└──────────┘                       │ (awaiting_   │
                                   │ confirmation)│
                                   └──────────────┘
```

| 状态 | 含义 | 下一步 |
|---|---|---|
| `claim` | 刚 crystallize，待 auto_confirm | 跑 `auto_confirm` |
| `confirmed` | 已升级，待 retry_pending | 跑 `retry_pending` |
| `completed` | 已融合，写入 processed | （终态） |
| `rejected` | 校验失败，丢弃 | （终态，丢弃） |
| `awaiting_confirmation` | retry_pending 内部状态 | 不处理，等下次 retry |

**关键**：retry_pending 只处理 `confirmed` 状态；`claim` 状态必须先 `auto_confirm` 升级。

## 4. 诊断 fusion 缺调度的检查清单

### 4.1 快速诊断

```bash
# 1. pending 队列状态
wc -l < ~/.hermes/state/rainevo/pending_fusion_write.jsonl

# 2. retry 计数（= 0 表示从未被 retry_pending 处理）
python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py status

# 3. 是否有 cron 调度
python3 -c "
import json
jobs = json.load(open('/Users/loyuran/.hermes/cron/jobs.json'))
for j in jobs.get('jobs', []):
    full = ' '.join([j.get('payload',{}).get('message',''), j.get('script',''), j.get('id','')])
    if 'auto_confirm' in full or 'retry_pending' in full or 'fusion_write' in full:
        print(f'  hit: {j.get(\"id\")}  {full[:100]}')
print('  done')
"
# 预期：除了 fusion-memory-l1-reindex 之外没有命中
```

### 4.2 症状映射

| 症状 | 根因 | 修法 |
|---|---|---|
| `pending_fusion_write.jsonl` wc -l > 0 且 retry=0 | auto_confirm 没人跑 | 手动跑 auto_confirm（见 §5） |
| `processed_fusion_write.jsonl` 长期不增长 | retry_pending 没人跑 | 手动跑 retry_pending（见 §5） |
| 召回某结论 recall 不到 | pending 没融合就搜不到 | 跑 retry_pending |
| 主公问"crystallize 没修好吗" | fusion 缺调度 | 跑 auto_confirm + retry_pending |

## 5. 临时手动修复（cron 没加前的兜底）

```bash
# Step 1: 升级 claim → confirmed（纯本地，无 LLM 成本）
python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py auto_confirm

# Step 2: 实际融合（可能调 LLM）
python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py retry_pending

# Step 3: 验证
python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py status
# 预期：Pending queue Entries: 0
```

## 6. 结构性修复（建议加 cron）

**问题**：`auto_confirm` + `retry_pending` 没有 cron 调度，每次都要手动跑。

**建议方案**（主公拍板后派青龙落地）：

### 6.1 新增 wrapper 脚本

`~/.hermes/scripts/cron/no_agent/fusion-pending-drain.sh`：

```bash
#!/usr/bin/env bash
set -uo pipefail

HERMES_HOME="${HERMES_HOME:-/Users/loyuran/.hermes}"
PY="$HERMES_HOME/venvs/hermes-runtime/bin/python"

$PY "$HERMES_HOME/skills/rainevo/scripts/memory_consolidation/fusion_write.py" auto_confirm
$PY "$HERMES_HOME/skills/rainevo/scripts/memory_consolidation/fusion_write.py" retry_pending
```

### 6.2 新增 Hermes cron

在 `~/.hermes/cron/jobs.json` 加一条：

```json
{
  "id": "fusion-pending-drain",
  "name": "Fusion pending queue drain",
  "agentId": "xuanwu",
  "schedule": { "kind": "cron", "expr": "*/30 * * * *", "tz": "Asia/Shanghai" },
  "sessionTarget": "isolated",
  "payload": {
    "kind": "noAgentScript",
    "message": "Runs scripts/cron/no_agent/fusion-pending-drain.sh without LLM.",
    "timeoutSeconds": 300
  },
  "no_agent": true,
  "script": "cron/no_agent/fusion-pending-drain.sh",
  "enabled": true
}
```

### 6.3 验收

- `pending_fusion_write.jsonl` 定期清空（Entries 0）
- `processed_fusion_write.jsonl` 持续增长
- `cli recall` 能召回新近 crystallize 的结论

## 7. 与 Pitfall 53 的闭环关系

| 阶段 | Pitfall | 责任 |
|---|---|---|
| 收口前必须 crystallize | Pitfall 53 | 大象收口流程 |
| crystallize 之后必须 drain | Pitfall 54 | cron 调度 / 手动兜底 |

**两者构成完整闭环**：crystallize（写）+ auto_confirm（升）+ retry_pending（融）= Rainevo memory 完整更新。

## 8. 实战背景（2026-06-16 hermes-agent 4-commit cleanup）

### 8.1 触发

主公问"Rainevo crystallize 这个没修好吗？"——暴露大象之前收口说"🟡 不主动触发 Rainevo crystallize"是错的。

### 8.2 诊断

| 阶段 | 命令 | 输出 |
|---|---|---|
| 1. crystallize | `cli crystallize` | `"ok": true, "atoms_added": 1` 写入 pending |
| 2. status | `fusion_write.py status` | Pending 8 / retry=min=max=0 |
| 3. auto_confirm | `fusion_write.py auto_confirm` | 8/8 confirmed |
| 4. retry_pending | `fusion_write.py retry_pending` | 8/8 completed (dual_write_status=rainevo_success) |
| 5. status | `fusion_write.py status` | Pending 0 / Processed 1126 (+8) |

### 8.3 收口

- ✅ 本次任务 4-revert 链的 5 个 atomic conclusions 已沉淀
- ⚠️ 暴露结构性 missing（fusion 管道无定时调度）
- 📋 已给主公 A/B/C 修复选项（推荐 A：加 cron）

## 9. 常见误区

| 误区 | 正确 |
|---|---|
| "crystallize 写完就完成" | 还要跑 auto_confirm + retry_pending |
| "crystallize 是异步后处理" | 是 commit 之前的硬步骤（gates.md 102 行） |
| "fusion-memory-l1-reindex 处理 pending" | 它只重建 L1 索引，不动 pending |
| "auto_confirm 调 LLM" | 纯本地校验，无 LLM 成本 |
| "pending 堆积不影响 recall" | pending 没融合就 recall 不到 |

## 10. 相关 Pitfall

- **Pitfall 41**（fresh verification 2 件套）—— 派工后防御
- **Pitfall 49**（白虎自驱 commit 闭环）—— 业务改动不转大象
- **Pitfall 53**（crystallize 是闭环硬步骤）—— 本文档对应
- **Pitfall 54**（fusion 管道缺调度）—— 本文档对应
