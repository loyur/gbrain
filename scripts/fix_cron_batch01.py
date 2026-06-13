#!/usr/bin/env python3
"""Fix cron jobs batch 0+1: remove lightContext/toolsAllow (13 tasks) + rewrite prompts (10 tasks)."""

import json
import sys
import re

JOBS_PATH = "/Users/loyuruan/.hermes/cron/jobs.json"

# ── Batch 0: cleanup only (remove lightContext, toolsAllow) ──
BATCH0_IDS = {
    "crawl-01-midnight",
    "crawl-03-noon",
    "huben-forward-regular",
    "huben-forward-final",
    "4f870ad3-cf6e-427f-b49b-37b17f24196a",
    "821e3498-85a2-40e3-b145-5a3b8e78c292",
    "715139d4-f863-432c-9686-c764148425ed",
    "bed995a5-962f-4a80-933e-7ba9b466f7e9",
    "f0533c96-c285-4a78-a46f-5e5700b93e64",
    "9a016110-cf1b-43c9-acd4-00afaff68588",
    "f8cfe63e-ea12-46d2-9be4-1ebd35e11040",
    "wiki-route-22-20-final",
    "skill-regression-gate-daily",
}

# ── Batch 1: prompt rewrite ──
# Each entry: (job_id, template, shell_command_extracted, task_name_cn, metrics_description)
BATCH1_TASKS = {
    # Template A tasks
    "finalize-pending-close-1505": {
        "template": "A",
        "task_name": "T+0 回转确认",
        "shell_cmd": "cd /Users/loyuruan/.hermes && skills/SupremeFormless/venv/bin/python skills/SupremeFormless/scripts/finalize_pending_closes.py",
        "metrics": "待确认的 pending_close 数量、确认结果",
    },
    "7200fc66-5158-4bd5-9227-377b21865cad": {
        "template": "A",
        "task_name": "回望-三策略自动监控",
        "shell_cmd": "/Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python /Users/loyuruan/.hermes/skills/SupremeFormless/backtest/run_all_strategies.py 2>/dev/null",
        "metrics": "各策略运行状态、backtest 结果概要",
    },
    "9552b781-3306-4561-b86e-0ee6cb573aa5": {
        "template": "A",
        "task_name": "形态选股",
        "shell_cmd": "cd /Users/loyuruan/.hermes && mkdir -p logs/pattern_selector && PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python skills/SupremeFormless/stock_pool/pattern_selector.py >> logs/pattern_selector/cron.log 2>&1 && echo HERMES_CRON_OK pattern-selector",
        "metrics": "选中股票数量、top 股票代码及评分",
    },
    "5f5f3fcd-adfb-4595-81b3-b64c2eec4f68": {
        "template": "A",
        "task_name": "评分再平衡",
        "shell_cmd": "cd /Users/loyuruan/.hermes && TUSHARE_EXTENSIONS_TIMEOUT_SECONDS=420 bash /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/run_score_cron_wrapper.sh >> /Users/loyuruan/.hermes/logs/system_crontab/supremeformless-score-rebalance.log 2>&1 && echo HERMES_CRON_OK score-rebalance",
        "metrics": "重新评分的股票数、评分变化统计",
    },
    "hindsight-s73-auto-close-loop-1630": {
        "template": "A",
        "task_name": "回望-S7→S3 自动闭环",
        "shell_cmd": "cd /Users/loyuruan/.hermes && mkdir -p logs/supremeformless && PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python skills/SupremeFormless/scripts/hindsight_s73_cron.py >> logs/supremeformless/hindsight_s73_cron.log 2>&1; echo \"EXIT_CODE=$?\"",
        "metrics": "分派的 task 数量、各 stage/status 分布",
    },
    "hindsight-verified-score-calc-1700": {
        "template": "A",
        "task_name": "回望-verified_score 批量计算",
        "shell_cmd": "cd /Users/loyuruan/.hermes && mkdir -p logs/supremeformless && PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python -m skills.SupremeFormless.analysis.hindsight.score_calculator --min-validation-count 1 >> logs/supremeformless/hindsight_score_calculator.log 2>&1; echo \"EXIT_CODE=$?\"",
        "metrics": "计算的 score 数量、平均分、高分占比",
    },
    "9cc9f901-edcf-48aa-a059-6bdd7f66e116": {
        "template": "A",
        "task_name": "星选资讯分析",
        "shell_cmd": "bash /Users/loyuruan/.hermes/skills/SupremeFormless/modules/xingxuan/run_xingxuan.sh",
        "metrics": "分析的资讯数、关注建议摘要",
    },
    # Template B tasks
    "f3287833-a736-4d31-9292-d62f12c4c49b": {
        "template": "B",
        "task_name": "Tushare 核心日更新",
        "update_type": "核心日更新",
        "shell_cmd": "set -o pipefail; cd /Users/loyuruan/.hermes/skills/SupremeFormless && export PYTHONPATH=/Users/loyuruan/.hermes && mkdir -p logs run/locks && bash scripts/run_tushare_group.sh core_daily_all 2>&1 | tee -a logs/run_tushare_group_core_daily_all_crontab.log",
    },
    "3c467cd5-9f7c-41bc-8713-d948b4f36892": {
        "template": "B",
        "task_name": "Tushare 全量周更新",
        "update_type": "全量周更新",
        "shell_cmd": "set -o pipefail; cd /Users/loyuruan/.hermes/skills/SupremeFormless && export PYTHONPATH=/Users/loyuruan/.hermes && mkdir -p logs run/locks && bash scripts/run_tushare_group.sh --all-weekly 2>&1 | tee -a logs/tushare_weekly_crontab.log",
    },
    "tushare-ths-member-weekly": {
        "template": "B",
        "task_name": "Tushare 同花顺会员",
        "update_type": "同花顺会员",
        "shell_cmd": "set -o pipefail; cd /Users/loyuruan/.hermes/skills/SupremeFormless && export PYTHONPATH=/Users/loyuruan/.hermes && mkdir -p logs run/locks && bash scripts/run_tushare_group.sh ths_member 2>&1 | tee -a logs/tushare_ths_member_weekly_crontab.log",
    },
}


def make_template_a(task_name, shell_cmd, metrics):
    """Generate prompt using Template A (评分/回望/选股)."""
    return f"""你是 {task_name} 执行 Agent。这是定时 cron 任务。

## 任务
执行 {task_name}，完成后汇报结果给主公。

## 执行步骤

1. 运行以下命令：
```bash
{shell_cmd}
```

2. 检查命令输出，提取关键信息：
   - 执行状态（成功/失败）
   - {metrics}
   - 耗时和异常

3. 如果命令失败（exit code ≠ 0），汇报错误信息。

## 输出格式
```
📊 {task_name} — YYYY-MM-DD HH:MM

✅ 状态: 成功/失败
📈 {metrics}
⚠️ 异常: {{如有}}
```

如果没有异常且执行正常，简洁汇报即可。"""


def make_template_b(task_name, update_type, shell_cmd, timeout_seconds):
    """Generate prompt using Template B (Tushare data sync)."""
    return f"""你是 Tushare 数据同步 Agent。这是定时 cron 任务。

## 任务
执行 {update_type} 数据同步，完成后汇报同步结果给主公。
此任务可能运行较长时间（timeout={timeout_seconds}秒），耐心等待。

## 执行步骤

1. 运行以下命令（timeout 必须设为 {timeout_seconds} 秒）：
```bash
{shell_cmd}
```

2. 检查命令输出，提取关键信息：
   - 同步了哪些数据组
   - 每组成功/失败/跳过的记录数
   - 总耗时
   - 是否有锁文件冲突（run/locks/）

3. 如果命令失败（exit code ≠ 0）：
   - 报告失败的数据组
   - 检查 logs/ 目录下的日志文件获取详细错误

## 输出格式
```
🔄 Tushare {update_type} — YYYY-MM-DD HH:MM

✅ 状态: 成功/部分成功/失败
📊 数据组:
  - {{组名}}: {{成功数}} 成功, {{失败数}} 失败
⏱️ 耗时: {{分钟}}
⚠️ 异常: {{如有}}
```"""


def main():
    # Load
    with open(JOBS_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    if isinstance(data, dict) and "jobs" in data:
        jobs = data["jobs"]
    else:
        jobs = data

    modified = []
    errors = []

    for job in jobs:
        job_id = job.get("id", "")

        # ── Batch 0: cleanup ──
        if job_id in BATCH0_IDS:
            payload = job.get("payload", {})
            changed = False
            if "lightContext" in payload:
                del payload["lightContext"]
                changed = True
            if "toolsAllow" in payload:
                del payload["toolsAllow"]
                changed = True
            if changed:
                modified.append((job_id, job.get("name", ""), "清理"))
            continue

        # ── Batch 1: prompt rewrite ──
        if job_id in BATCH1_TASKS:
            task_info = BATCH1_TASKS[job_id]
            payload = job.get("payload", {})
            timeout = payload.get("timeoutSeconds", 300)

            if task_info["template"] == "A":
                new_prompt = make_template_a(
                    task_info["task_name"],
                    task_info["shell_cmd"],
                    task_info["metrics"],
                )
            elif task_info["template"] == "B":
                new_prompt = make_template_b(
                    task_info["task_name"],
                    task_info["update_type"],
                    task_info["shell_cmd"],
                    timeout,
                )
            else:
                errors.append(f"Unknown template for {job_id}")
                continue

            # Set new prompt
            payload["message"] = new_prompt

            # Ensure thinking is off
            payload["thinking"] = "off"

            # Remove legacy fields
            if "lightContext" in payload:
                del payload["lightContext"]
            if "toolsAllow" in payload:
                del payload["toolsAllow"]

            modified.append((job_id, job.get("name", ""), "重写"))

    # Write back
    with open(JOBS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"✅ 修改完成: {len(modified)} 个任务")
    print()
    print("修改摘要:")
    print("-" * 80)
    for job_id, name, action in modified:
        print(f"  {action:4s} | {job_id[:40]:<42s} | {name}")
    print("-" * 80)
    print(f"总计: {len(modified)} 个任务")

    if errors:
        print(f"\n⚠️ 错误: {errors}")

    if len(modified) != 23:
        print(f"\n⚠️ 警告: 预期修改 23 个任务，实际修改 {len(modified)} 个")
        sys.exit(1)


if __name__ == "__main__":
    main()
