#!/usr/bin/env python3
"""Hermes cron health watcher — no-agent 纯脚本版。

读取 cron/jobs.json，检查 last_status=error 和 last_delivery_error 非空的 job。
只在发现异常时输出告警，无异常则静默退出。
"""
import json, os, sys
from datetime import datetime, timezone, timedelta

HERMES_HOME = os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes"))
JOBS_PATH = os.path.join(HERMES_HOME, "cron", "jobs.json")
SILENT_TAGS = ("Insufficient Balance", "402", "field validation failed",
               "BLOCKED", "stale_stream_kill", "Broken pipe",
               "no_usable_data", "transient error", "TimeoutError",
               "attempt 1/4", "RemoteDisconnected")

def get_signals(jobs):
    errors = []
    for j in jobs:
        if not j.get("enabled", True):
            continue
        status = j.get("last_status")
        error = j.get("last_error") or j.get("last_delivery_error") or ""
        if status == "error" and error:
            # 过滤已知预期错误
            if any(t in error for t in SILENT_TAGS):
                continue
            errors.append(j)
    return errors

def main():
    if not os.path.exists(JOBS_PATH):
        print(f"[INFO] jobs.json not found at {JOBS_PATH}", file=sys.stderr)
        sys.exit(0)

    with open(JOBS_PATH) as f:
        data = json.load(f)

    jobs = data.get("jobs", [])
    errors = get_signals(jobs)

    if not errors:
        # 静默退出
        sys.exit(0)

    now = datetime.now(timezone.utc).astimezone()
    print(f"# Cron Health Watcher — {now.strftime('%Y-%m-%d %H:%M %Z')}")
    print()
    print(f"发现 {len(errors)} 个异常 job：")
    print()
    for j in errors:
        name = j.get("name", j["id"])
        last_err = j.get("last_error") or ""
        del_err = j.get("last_delivery_error") or ""
        last_run = j.get("last_run_at", "?")
        print(f"## {name} ({j['id']})")
        print(f"  - 末次运行: {last_run}")
        print(f"  - 状态: {j.get('last_status', '?')}")
        if last_err:
            print(f"  - 错误: {last_err[:200]}")
        if del_err:
            print(f"  - 投递错误: {del_err[:200]}")
        print()

if __name__ == "__main__":
    main()
