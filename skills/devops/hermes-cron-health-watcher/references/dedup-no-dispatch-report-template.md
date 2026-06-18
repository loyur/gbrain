# Dedup "no-dispatch" 报告模板（all-jobs-in-dedup 模式）

> 适用场景：watcher 扫到 N 个 `last_status="error"` jobs，但全部命中 dedup 规则（fix 已 commit + post-failure + 未到下次窗口 + 非高后果）。watcher 决定**不派工**，输出"等下次调度窗口验证"报告。

## 报告骨架

```markdown
# cron-heal-watcher 巡检报告

**巡检时间**：YYYY-MM-DD HH:MM Asia/Shanghai
**Cron 总数**：N enabled jobs
**异常级别**：低（全部 M 个 error job 已有 recent fix，等待下次调度窗口验证）

## 异常表

| job_id | 名称 | last_status | consecutive_failures | recent fix commit | 距下次调度 | 处理状态 |
|---|---|---|---|---|---|---|
| <id> | <name> | error (YYYY-MM-DD HH:MM) | N | `<short-sha>` <one-line desc> | X 时间 | 等待下次调度窗口验证 |
| ... |

## 证据

- `jobs.json`：M 个 `last_status="error"`、全部 `last_delivery_error=null`、无 `last_run_at` 缺失
- 输出物摘要（每个 error job 一行）：
  - `<job-id>/<latest>.md`: <错误类型 1-3 词>（<关键 token>）
- `state/cron_heal_state.json`：M 个 job 都已 `suspended=false`、`total_heals>=1`，处于自愈持续跟进状态
- `git log`：
  - 今日 (YYYY-MM-DD) 新增 `<sha>` <desc>
  - 早前有 `<sha>` <desc>

## 派工决策：暂不派工

**理由**（按巡检项 4 + 派工前去重规则）：

1. **<job 1>**：<fix commit 时间> 已 commit `<sha>` <one-line>；<last_error 时间> 失败发生在 fix 之前，下次 <next_run> 跑应验证新 fix。consecutive_failures=N 未达阈值。
2. **<job 2>**：<类似论证>
3. ...

M 个 job 都不在 `suspended=true` 状态、未到 suspend 阈值 (consecutive=3)、均处于"已 commit 修复但未到下次调度窗口"的 dedup 模式 → **等待下次调度窗口验证**，不重复派工。

## 已知遗留（非本次异常，仅记录）

`git status --short` 显示 working tree 有未提交改动（`<M/N files>`），属于上轮巡检/skill 维护产物，与当前 M 个 cron 失败无直接关联，未影响本轮自愈判定；按白虎边界不在本轮处置。

## 风险/未确认项

- **无**：M 个失败均非高后果/不可逆动作；fix 已 commit 且不涉及权限/凭证/provider/SQL/迁移/对外发送。
- **需观察**：下轮 (YYYY-MM-DD HH:MM) `<最早验证窗口的 job>` 是最早验证窗口，若再失败且 <关键错误指纹>，需升级朱雀分析 <可能根因>。
```

## 填写要点

### 异常表

- 列出**所有** `last_status="error"` 的 enabled job，不漏一个
- `consecutive_failures` 取自 `state/cron_heal_state.json`（仅作辅助确认，**不**作派工依据；如该 job 不在 heal_state 中则写"n/a"）
- `recent fix commit` 用短 SHA + 一行描述（从 `git log --oneline -1 -- <path>` 取）
- `距下次调度` 用相对时间（"~1 小时" / "2 天" / "X 时间"），便于主公扫一眼
- `处理状态` 统一写"等待下次调度窗口验证"（dedup 模式标准用语）

### 派工决策理由

- 必须**逐 job 论证**（不是笼统"全部命中 dedup"）
- 每条理由包含：fix commit 时间、last_error 时间、consecutive_failures 数值、是否到下次窗口
- 用"`fix 时间 > failure 时间`"明确 post-failure 关系

### 风险/未确认项

- 必须给出**最早验证窗口的具体时间**和具体 job
- 给出**升级朱雀的触发条件**（指纹 + 失败次数）
- 这一节是"留给下轮 watcher 的 hook"，必须具体

## 实战参考

- 2026-06-18 12:01 巡检（4 jobs 全 dedup 模式）：tushare-ths-member-weekly / huben-forward-regular / huben-forward-final / auto_evolution_dispatcher 全部命中 fix commit post-failure
- 最早验证窗口：huben-forward-regular 2026-06-18 13:00（~1 小时）

## 与"派工报告"的区别

| 维度 | dedup 报告（本模板） | 派工报告 |
|---|---|---|
| 派工动作 | 0 个 | ≥1 个（"已派青龙/等待青龙回传"） |
| 报告用词 | "等待下次调度窗口验证" | "已派青龙 / 等待青龙回传 / 等待下轮验证" |
| 表头"异常级别" | 低 | 中/高（按失败 job 类型） |
| "派工决策"节 | 写"暂不派工" | 写派工命令 / brief 路径 |
| 风险节 | 给"升级朱雀的触发条件" | 给"青龙回传后大象验收清单" |

两套模板互补：派工报告追踪"在修"，dedup 报告追踪"待验证"。watcher 每次跑根据实际命中情况二选一。
