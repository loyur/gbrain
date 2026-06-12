# Cron State Init Failure — Crawl Jobs (2026-06-12)

## 症状

六个 crawl 系列定时任务（crawl-01-midnight 到 crawl-05-evening + 雪球独立窗口）在 `jobs.json` 中 `enabled: true`、cron 表达式正确，但 `last_run_at` 和 `last_status` 始终为 null。

对比能正常调度的 job（如 `aa0a51e3` 金斧头离峰补预处理），`state` 字段差异明显：

| Job | state | last_run_at |
|-----|-------|-------------|
| crawl-01-midnight | `{}` (空对象) | null |
| crawl-02-morning | `{}` (空对象) | null |
| crawl-03-noon | `{}` (空对象) | null |
| crawl-04-post-market | `{}` (空对象) | null |
| crawl-05-evening | `{}` (空对象) | null |
| dd274ee2 雪球独立窗口 | `{}` (空对象) | null |
| aa0a51e3 金斧头补预 | `"scheduled"` (字符串) | 2026-06-12T03:31 ✅ |
| huben-forward-regular | `"scheduled"` (字符串) | 2026-06-12T07:03 ✅ |

## 根因

Job 通过外部工具批量写入 `jobs.json` 时，`state` 字段写入了空对象 `{}` 而非字符串 `"scheduled"`。

Hermes cron scheduler 的 tick 循环：
1. 发现 `next_run_at` 在过去 → 触发恢复路径
2. 恢复路径以 `now` 为基准重算 `next_run_at` → 跳到下一个周期
3. 下一次 tick 重复上述过程 → job 永远被 fast-forward，从不执行

Gateway 每天多次重启（日志中可见 `Cron ticker stopped` / `started`），每次重启后 tick 时间偏移，加剧了跳过循环。

## 修复

```python
import json
from datetime import datetime, timezone, timedelta
from croniter import croniter
from pathlib import Path

jobs_file = Path.home() / ".hermes/cron/jobs.json"
data = json.loads(jobs_file.read_text())
now = datetime.now(timezone(timedelta(hours=8)))

crawl_ids = [
    "crawl-01-midnight", "crawl-02-morning", "crawl-03-noon",
    "crawl-04-post-market", "crawl-05-evening",
    "dd274ee2-dd2d-4655-880b-b329544c301f",
]

for j in data["jobs"]:
    if j["id"] in crawl_ids:
        j["state"] = "scheduled"
        sched = j.get("schedule", {})
        if sched.get("kind") == "cron":
            j["next_run_at"] = croniter(sched["expr"], now).get_next(datetime).isoformat()

jobs_file.write_text(json.dumps(data, indent=2, ensure_ascii=False))
```

修复后六个 job 全部恢复正常调度。

## 教训

1. **`state` 必须是字符串**（`"scheduled"` / `"paused"`），空对象 `{}` 是非法值
2. **`last_status` / `last_run_at` 为 null 不代表 job 禁用**——可能是 state 初始化失败
3. **对比能跑和不能跑的 job 的 `state` 字段类型**（`type(state)` 是 str 还是 dict）是快速定位此类问题的方法
4. 批量写入 `jobs.json` 时应确保 `state: "scheduled"` 和有效的 `next_run_at`
