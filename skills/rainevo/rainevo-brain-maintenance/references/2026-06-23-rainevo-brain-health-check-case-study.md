# Rainevo 体检 5 项落地实战案例（2026-06-23）

> 这是 `rainevo-brain-maintenance` skill 的首个落地案例，供未来对照。
> 完整复盘，可作为新会话的起点模板。

## 起点

主公发起："做一下 rainevo 记忆健康度体检"

大象直接调 MCP 工具（不派工）跑体检：

| 工具 | 用途 |
|---|---|
| `mcp__rainevo__run_doctor` | 总览 health_score + 30 子检查 |
| `mcp__rainevo__get_health` | embed/link/timeline/orphan 子分 |
| `mcp__rainevo__schema_stats` | per-type 覆盖度 |
| `mcp__rainevo__get_status_snapshot` | sync_freshness + cycle_freshness |
| `mcp__rainevo__find_orphans` | 无 inbound 页面（**注意 2.3MB 大数据**） |
| `mcp__rainevo__schema_lint` | schema 警告 |

体检输出 brain_score 54/100，top issues 4 类：
1. `brain_score 54`（子分：links 5/25, timeline 1/15, orphans 3/15）
2. `contextual_retrieval_coverage warn`（15920 页 old chunker_version, 36161 页未跑 CR ladder）
3. `links_extraction_lag 13% stale`
4. `cycle_freshness stale`（autopilot 失效）

## 派工

主公："逐项全部落地，如果是不同角色就可以并行派工"

大象拆 5 项（P0/P1/P2/P3 + 备注 autopilot 修复）：

### Wave 1（立即并行，3 子任务）
| 任务 | 角色 | 工具 |
|---|---|---|
| P0 reindex | 大象+玄武 | `terminal(background=true, notify_on_complete=true)` |
| P2 autopilot 排查 | 白虎 | `delegate_task` |
| P3 orphan 抽样 | 白虎 | `delegate_task` |

### Wave 2（等 P3 报告）
| P1.5 back-link 注入 | 玄武 | `delegate_task` |

## 子任务超时（3/3）

| Task | 状态 | 根因 |
|---|---|---|
| P3 白虎 | ❌ 600s timeout | `mcp__rainevo__find_orphans` 返回 2.3MB |
| L1 autopilot 修复 | ❌ 600s timeout | `gbrain autopilot --install` subprocess 复杂 |
| P3.5 重抽 | ❌ 600s timeout | `max_iterations` 截断 |

**关键决策**：每次 subagent timeout 后，大象**自检产物 + 重派或拆任务**，不放弃。

## 关键决策点

### 1. P0 reindex → P0' dream 切换
21min 跑 0.5% + 撞 bge-m3 context length → 大象 kill + 改跑 `gbrain dream`（terminal background，~5min EXIT=0）。

### 2. P3 → P3.5 强制 psql 验证
P3 写 slug 凭猜测 → 0/13 失败 → P3.5 Brief 加硬规则："每个 slug 必须 psql 验证存在后再写"。

### 3. P3.5 max_iterations 截断 → 大象兜底
P3.5 没写出 JSON v2 但 summary 数据齐全 → 大象读 summary + 写文件 + 派玄武 P1.5。

### 4. L1 → L1.5 拆 commit 收口
L1 完成 5 步操作但没 commit（working tree 堆 424 项其他 D）→ 拆 L1.5 只 commit 白虎单文件（`profiles/xuanwu/config.yaml` + `scripts/cron/no_agent/<id>.sh`），不动其他 D。

## 最终结果

```
🏃 0跑 | ✅ 7完（5 派工 + 2 派工变体） | ⏸ 0阻 | 🚫 1 取消（P0 reindex）
```

| 指标 | 体检前 | 现在 | Δ |
|---|---|---|---|
| HEALTH_SCORE | 90 | 55 | -35（暴露更多子问题） |
| BRAIN_SCORE | 70 | 70 | 持平 |
| brain_score | 54 | 54 | 持平（结构性问题仍存） |
| **graph_signals_coverage** | 11.1% | **19.1%** | **+8pp** ✅ |
| **links_extraction_lag** | 13% | **4%** | **-9pp** ✅ |
| embed_staleness | 936 | 512 | -424 ✅ |
| cycle_freshness | stale | **fresh** | ✅ |
| autopilot installed | false | **true** (pid 92965) | ✅ |

**commit**：9121b748 fix(rainevo): restore autopilot daemon wrapper + add dream fallback cron

## 教训（已沉淀到 skill）

1. **600s timeout 反复出现**（Pitfall B.1）→ 拆任务 + CLI 替代 MCP + terminal background 切换
2. **max_iterations 截断**（Pitfall B.2）→ 大象用 summary + write_file 兜底
3. **slug 必须 psql 验证**（Pitfall B.3）→ Brief 强制硬规则
4. **白虎 L1 + L1.5 拆 commit**（Pitfall B.4）→ 单文件 add，避免污染 pending tree

## 持仓操作（附带 session）

主公手动操作 7 笔持仓：
- 高测股份 2 笔 margin-sell（融资平仓 134231 股）
- 信维通信 5 笔 buy（新建仓 9500 股 @ 加权 95.6185）

派白虎 L2 录入 SF 系统 → 7/7 success。

| 指标 | before | after |
|---|---|---|
| 融资负债 | 1,644,911 | **54,626** (-96.7%) |
| 可用现金 | 1,644,918 | **736,420** |
| 持仓 | 高测 134231 股 | **信维 9500 股** |

## 已知未做

| # | 项 | 推荐动作 |
|---|----|----------|
| 1 | brain_score 54/100 | 仍需 ~29000 → 14500 批量 link 注入 |
| 2 | CR ladder 覆盖率 | `gbrain reindex --markdown` 已知慢+context length |
| 3 | pack 升级 gbrain-base → gbrain-base-v2 | `(manual)` 待主公拍板 |
| 4 | extract_atoms backlog 1724 | `gbrain dream --phase extract_atoms --drain`（autopilot 恢复后自跑） |

## 产出文件

| 文件 | 用途 |
|------|------|
| `/tmp/autopilot-cycle-diagnosis-20260623.md` | P2 根因 12.1KB |
| `/tmp/orphan-sample-report-20260623.md` | P3 旧版（slug 错） |
| `/tmp/orphan-sample-report-v2-20260623.md` | P3.5 新版 19KB |
| `/tmp/link-injection-list-20260623.json` | P3 旧 JSON（已废） |
| `/tmp/link-injection-list-20260623-v2.json` | P3.5 新 JSON 11.4KB |
| `/tmp/p1-task-report-20260623.md` | 玄武 P1 失败报告 |
| `/tmp/p15-link-results.log` | 30 条 link 注入日志 |
| `/tmp/p15-link-injection-report-20260623.md` | P1.5 收口报告 |
| `/tmp/dream-20260623.log` | dream 完整日志 |
| commit `9121b748` | autopilot 修复 + cron 兜底 |
