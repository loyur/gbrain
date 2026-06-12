# Cron 健康报告编译模式

> 适用于：大象被 cron 唤醒时，系统性地编译全天 cron 健康报告。

## 触发条件

任何 cron 会话需要产出健康报告时：
- `HERMES_CRON_SESSION=1` 环境变量确认是 cron 上下文
- 无具体 payload 指令（正常间隙唤醒）或需要汇总全貌时
- rainevo-maintain 每 2h 巡检轮次

## 流程

### 第一步：读 jobs.json

```python
# 手动解析（无需依赖 cronjob tool）
import json
with open("/Users/loyuruan/.hermes/cron/jobs.json") as f:
    data = json.load(f)
jobs = data.get("jobs", [])
```

### 第二步：标记今日运行

检查每个 job 的 `last_run_at` 字段是否包含今日日期：

```python
from datetime import datetime, timezone, timedelta
tz = timezone(timedelta(hours=8))
today = datetime.now(tz).strftime("%Y-%m-%d")

today_jobs = []
for j in jobs:
    lr = j.get("last_run_at", "")
    if lr and lr.startswith(today):
        today_jobs.append(j)
```

### 第三步：检测异常

对今日运行的 jobs 检查三个维度：

| 指标 | 正常 | 异常 |
|------|------|------|
| `last_status` | `"ok"` | `"error"`, `"timeout"`, `null` |
| `last_error` | `null` | 有具体错误消息 |
| `last_delivery_error` | `null` | 字符串 |

**⚠️ 投递错误 vs Job 错误的分辨：**
- `last_status="ok"` + `last_delivery_error` 有值 → 100% 是投递限速（best-effort 模式），job 本身成功
- `last_status` 异常 + `last_delivery_error` 有值 → 双丢，需报告
- Weixin 限速单次不稳不重复报告（除非同一 job 连续 3+ 轮限速）

### 第四步：提取交付错误详情

快速扫描所有有 delivery_error 的 job：

```python
del_errs = [
    j for j in jobs 
    if j.get("last_delivery_error")
]
for d in del_errs:
    print(f"{d['name']}: status={d.get('last_status')} | error={d.get('last_delivery_error','')[:80]}")
```

### 第五步：提取即将运行的 jobs

```python
# 按时间排序 upcoming jobs（已排序或手动筛选）
upcoming = [j for j in jobs if j.get("enabled", False)]
for j in upcoming:
    nr = j.get("next_run_at", "")
    if nr:
        # 格式化输出：时间 | Job 名 | Role
        pass
```

### 第六步：编译报告格式

```
🐘 Cron 健康报告 — {日期} ({周几}) {时间} CST

概况：今日 M 个已执行 job，全部 ok/info/warn

需关注：
1. {问题 1} — {结论}
2. {问题 2} — {结论}

今晚排班：
{时间} | {Job 名} | {角色}

周末排班：
{时间} | {Job 名} | {角色}

总结：{一句话结论}
```

**格式约束：**
- 先概况（数字总结）
- 再需关注（bullet point，每条不超过 2 行）
- 排班简短参考（表格或列表）
- 以"没有 blocking 问题"或具体 action item 结尾

### 第七步：决策是否投递

| 情况 | 行为 |
|------|------|
| 全部 ok，无异常 | `[SILENT]` — cron 自动抑制 |
| 有发现（新异常/已知问题变化） | 输出完整报告（自然投递到配置的目标渠道） |

## Pitfalls

- **`last_status: "ok"` 不保证执行** — 如果 agentId 非 main 但路由失败，状态仍为 ok。必须交叉验证日志文件或产出物。
- **不要重复报告 Weixin 限速** — 单次限速是 best-effort 的预期行为。仅在连续 3+ 轮限速或 job 本身失败时才报告。
- **避免产出巨量排班表** — 用户只关心差异和异常，排班只需简短参考。未来短期（当晚）和远期（周末/下周）分开。
- **长 cron 会话中用 todo list** — 当分析涉及大量 jobs（20+），用 todo list 跟踪进度，避免中途遗忘。
