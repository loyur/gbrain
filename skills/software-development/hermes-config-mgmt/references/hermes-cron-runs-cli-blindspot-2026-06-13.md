# Cron-heal-watcher CLI 盲点：`hermes cron runs` 子命令不存在

> 发现日期：2026-06-13
> 影响：所有 cron job 的 run history 检查均静默失败

## 现象

`cron_heal_watcher.py` 对每个 job 调用 `hermes cron runs <job_id>` 以检查运行历史。
2026-06-13 08:34 CST 的执行输出显示全部 54 个 job 的该调用均报：

```
WARN job=<id> hermes cron runs exit=2 output=usage: hermes cron [-h] [--accept-hooks]
                   {list,create,add,edit,pause,resume,run,remove,rm,delete,status,tick}
                   ...
hermes cron: error: argument cron_command: invalid choice: 'runs'
job=<id> name='<name>' has no recent runs
```

## 根因

`hermes cron` CLI 的子命令集合中 **没有** `runs` 子命令。
自 Hermes CLI 重构以来（具体版本不明），该子命令已被移除或从未存在。

当前可用的子命令：
`list`, `create`, `add`, `edit`, `pause`, `resume`, `run`, `remove`, `rm`, `delete`, `status`, `tick`

最接近的替代是 `status`（可能提供运行状态概览），其次是通过 `cron/output/<job-id>/` 目录直接读取产出文件。

## 影响范围

- 所有 54 个 cron job 的 `hermes cron runs` 调用全部失败
- 脚本视失败为"无最近运行"（`has no recent runs`），**静默吞掉错误**
- heal watcher 的 `RUNS_VERIFIED` / `runs_scanned` 信号始终为空
- 任何 job 的实际运行历史（失败、超时、重试）都无法通过此路径被 heal watcher 感知

## 被掩盖的真实数据

Heal watcher 可通过 `cron/output/<job-id>/` 下的产出文件判断：

```bash
ls /Users/loyuruan/.hermes/cron/output/<job-id>/2026-06-13_*.md 2>/dev/null
```

文件内容含义：
- `[SILENT]` → 任务无产出（可能是空跑/静默成功）
- 有实际内容 → 任务正常执行
- 不存在 → 任务未触发

## 建议修复路径

### 方案 A：替换为 `hermes cron status`

在 `cron_heal_watcher.py` 中将 `hermes cron runs <id>` 替换为 `hermes cron status <id>`。
需先验证 `hermes cron status <id>` 的输出格式是否包含所需信息。

### 方案 B：直接读取产出文件（更可靠）

```python
import json, glob, os
from pathlib import Path

CRON_OUTPUT = os.path.expanduser("~/.hermes/cron/output")

def get_latest_output(job_id):
    pattern = f"{CRON_OUTPUT}/{job_id}/*.md"
    files = sorted(glob.glob(pattern), reverse=True)
    if not files:
        return None, "NO_OUTPUT_FILE"
    latest = files[0]
    content = Path(latest).read_text().strip()
    mtime = os.path.getmtime(latest)
    return latest, content[:200]
```

### 方案 C：直接读 jobs.json metadata

```python
def get_job_metadata(job_id):
    data = json.load(open(JOBS_PATH))
    for j in data["jobs"]:
        if j["id"] == job_id:
            return {
                "last_run_at": j.get("last_run_at"),
                "last_status": j.get("last_status"),
                "last_error": j.get("last_error"),
                "last_delivery_error": j.get("last_delivery_error"),
            }
    return None
```

## 关联：周末 cron 日志误报

2026-06-13（周六）的 heal watcher 巡检中，以下 CRAWL_MISSING 告警为周末/调度时间导致的已知假阳性：

| slot | 原因 |
|------|------|
| `crawl-04-post-market` | 仅 Mon-Fri 调度，周六无日志正常 |
| `crawl-05-evening` | 20:04 才触发，08:34 时还没跑 |
| `crawl-02-morning` | 日志文件不在 `system_crontab/` 下，08:08 实际已运行 |

建议：heal watcher 检查 crawl 日志时，应先根据 `jobs.json` 中的 schedule 表达式判断当前日/时是否在调度窗口内，跳过非调度窗口的日志缺失告警。
