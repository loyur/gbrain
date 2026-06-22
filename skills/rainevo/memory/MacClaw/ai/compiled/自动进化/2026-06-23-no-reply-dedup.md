# auto-evolution No reply dedup 案例

## 元数据

| 字段 | 值 |
|---|---|
| 事件日期 | 2026-06-22 |
| job_id | `8ab3eccd-36a3-4099-a0b6-f1c702e31039` |
| last_status | error (final_blocked) |
| last_run_at | 2026-06-22T05:01:33+08:00 |
| next_run_at | 2026-06-23T05:00:00+08:00 |
| 根因类型 | 模型层空响应（非代码 bug） |

## 1. 触发条件

auto-evolution dispatcher (job `8ab3eccd`) 报 `final_blocked`，last_error 含 `No commit reason: unrecognized baihu output, no execution evidence`。

## 2. 识别信号（fingerprint）

raw_log 第一行 = 以下精确匹配：

```
⚠️ No reply: the model returned empty content after retries and any fallback providers.
```

已 fresh verified（2026-06-23 00:30 青龙）：
`/Users/loyuruan/.hermes/reports/agent_artifacts/2026-06-22/auto_evolution_2026-06-22_20260622_050038_baihu_raw.log` 第一行确认匹配。

## 3. 五种上游 reason（共享同一前缀 fingerprint）

| # | reason | 说明 |
|---|---|---|
| 1 | `empty_response_exhausted` | 模型返回空 content，重试链耗尽 |
| 2 | `all_retries_exhausted_no_response` | 所有重试均无响应 |
| 3 | `partial_stream_recovery` | 部分流恢复失败 |
| 4 | `fallback_prior_turn_content` | fallback 优先轮内容缺失 |
| 5 | `interrupted_during_api_call` | API 调用过程中断 |

五种 reason 底层根因相同：provider 余额/模型状态问题导致 hermes fallback 链耗尽 → dispatcher 收到 "No reply" → 解析不到 DONE/BLOCKED → final_blocked。

## 4. dedup 判定规则

cron-heal-watcher 6h 周期巡检命中此 fingerprint 时：

1. 检查 raw_log 第一行是否匹配 "⚠️ No reply:" 前缀
2. 匹配 → **直接 dedup，不派青龙修代码**
3. 匹配 → **不派朱雀研究**（上轮 600s 超时已验证 deep-research 对此无效）
4. 仅在 dedup note 记录周期计数

**关键判断**：No reply 是模型层信号，不是 dispatcher 解析 bug。任何修 dispatcher parse 逻辑的尝试都不会根治。

## 5. 升级主公条件

连续 ≥3 个 6h 周期（即 18h+）持续命中 No reply fingerprint：

→ 升级主公确认 provider 充值策略 / 模型可用性

升级前不做任何代码改动尝试。

## 6. next_run_at 跟踪

- next_run_at: 2026-06-23T05:00:00+08:00
- 跟踪动作：05:00 后检查 wiki record 是否同样 No reply
  - 如是 → 维持 dedup，周期计数 +1
  - 如否（正常产出）→ 清除 dedup 状态，恢复正常巡检

## 历史记录

| 周期 | 时间 | 结果 |
|---|---|---|
| #1 | 2026-06-22T05:01 | No reply → final_blocked |
| #2 | 2026-06-23T00:27 | watcher 命中，dedup 生效（本案例） |
