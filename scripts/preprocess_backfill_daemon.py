#!/usr/bin/env python3
"""预处理历史积压回填 daemon（状态驱动、串行、可断点续传）。

设计要点（详见 plan）：
  - 复用 preprocess_batch.py 做实际处理，daemon 只做外层循环编排
  - 状态驱动：每轮查 PG pending_count，0 则结束当前阶段
  - 断点续传天然成立：PG llm_preprocess IS NULL + queue.db success 双重幂等，
    daemon 中断重启后自动从断点继续
  - 退出码陷阱：preprocess_batch.py 1 条失败就 exit 1，daemon 解析 stdout JSON stats
    判断"本批消费完"，不靠 exit code
  - 两阶段：先跑主批次（中短内容），再跑超长内容批次

用法:
    # 前台跑（看日志）
    python3 scripts/preprocess_backfill_daemon.py

    # 后台跑
    nohup python3 scripts/preprocess_backfill_daemon.py > /tmp/preprocess_backfill.out 2>&1 &

    # 自定义参数
    python3 scripts/preprocess_backfill_daemon.py --batch-size 500 --max-len-main 2000 --min-len-long 2000
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERMES_HOME = Path(__file__).resolve().parent.parent
VENV_PYTHON = HERMES_HOME / "skills" / "SupremeFormless" / "venv" / "bin" / "python3"
BATCH_SCRIPT = HERMES_HOME / "skills" / "SupremeFormless" / "scripts" / "crawling" / "preprocess_batch.py"
PROGRESS_FILE = Path("/tmp/preprocess_backfill_progress.json")

# 默认分阶段配置
DEFAULT_BATCH_SIZE = 1000          # 每批拉多少条
DEFAULT_LOOKBACK_HOURS = 10000     # 覆盖全部历史（≈416 天）
DEFAULT_MAX_LEN_MAIN = 2000        # 主批次：中短内容（≤2000 字符）
DEFAULT_MIN_LEN_LONG = 2000        # 末批次：超长内容（≥2000 字符）
DEFAULT_BATCH_TIMEOUT_MAIN = 7200  # 主批次单批超时 2h（1000 条 × ~3s ≈ 50min，留足余量）
DEFAULT_BATCH_TIMEOUT_LONG = 14400 # 末批次单批超时 4h（超长内容更慢）
MAX_CRASH_RETRIES = 3              # 连续崩溃重试上限
CRASH_BACKOFF_SECONDS = 60         # 崩溃后退避
INTER_BATCH_SLEEP = 5              # 批次间喘息，避免 LLM 限流
STAGNATION_ROUNDS = 3              # pending_count 连续 N 轮不下降 → 死循环保护


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def count_pending(min_len: int = 0, max_len: int = 0) -> int:
    """查 PG 里符合长度条件的 pending 条数。"""
    # 通过子进程调用，避免 daemon 直接 import psycopg（保持 daemon 轻量、独立）
    code = (
        "import sys; sys.path.insert(0, '" + str(HERMES_HOME) + "');\n"
        "from skills.SupremeFormless.core.settings import get_db_url; import psycopg;\n"
        "url = get_db_url();\n"
        "with psycopg.connect(url) as conn, conn.cursor() as cur:\n"
        "    sql = 'SELECT count(*) FROM news_data WHERE extended_fields->>\\'llm_preprocess\\' IS NULL';\n"
        + (f"    sql += ' AND length(content) >= {min_len}';\n" if min_len > 0 else "")
        + (f"    sql += ' AND length(content) <= {max_len}';\n" if max_len > 0 else "")
        + "    cur.execute(sql); print(cur.fetchone()[0])\n"
    )
    result = subprocess.run(
        [str(VENV_PYTHON), "-c", code],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        log(f"  count_pending 查询失败: {result.stderr.strip()[:200]}")
        return -1
    try:
        return int(result.stdout.strip())
    except ValueError:
        log(f"  count_pending 解析失败: {result.stdout.strip()[:200]}")
        return -1


def run_one_batch(batch_args: list[str], timeout: int) -> dict | None:
    """跑一批 preprocess_batch.py，返回解析的 stats dict；崩溃返回 None。"""
    env = os.environ.copy()
    env["HERMES_HOME"] = str(HERMES_HOME)
    # 加载 .env 让 GLM_API_KEY 等凭据可用（与 cron wrapper 一致）
    env_file = HERMES_HOME / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip("'\"")
            if k and k not in env:
                env[k] = v

    # 与 run_preprocess_batch.sh wrapper 一致：把 GLM_* 映射成 remote backend 配置。
    # daemon 直接调 preprocess_batch.py（绕过 wrapper），必须自己设这些，否则
    # preprocess_item_with_fallback 选不对 backend，全部 instant fail。
    env.setdefault("SF_CRAWLER_PREPROCESS_BACKEND", "remote")
    env.setdefault("SF_CRAWLER_PREPROCESS_REMOTE_BASE_URL",
                   env.get("GLM_BASE_URL", "https://open.bigmodel.cn/api/coding/paas/v4"))
    env.setdefault("SF_CRAWLER_PREPROCESS_REMOTE_API_KEY", env.get("GLM_API_KEY", ""))
    env.setdefault("SF_CRAWLER_PREPROCESS_REMOTE_MODEL", "glm-5-turbo")

    cmd = [str(VENV_PYTHON), str(BATCH_SCRIPT)] + batch_args
    log(f"  启动子进程: {' '.join(batch_args)}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        log(f"  ⚠ 子进程超时 ({timeout}s)")
        return None

    stdout = result.stdout.strip()
    # 解析末尾的 JSON stats（main() 用 json.dumps(stats, indent=2) 多行输出）
    # 从 stdout 末尾往前找最后一个完整的 {...} 对象
    stats = None
    last_brace = stdout.rfind("}")
    if last_brace != -1:
        # 从最后一个 } 往前找匹配的 {
        depth = 0
        for i in range(last_brace, -1, -1):
            if stdout[i] == "}":
                depth += 1
            elif stdout[i] == "{":
                depth -= 1
                if depth == 0:
                    candidate = stdout[i : last_brace + 1]
                    try:
                        parsed = json.loads(candidate)
                        if isinstance(parsed, dict) and "total" in parsed:
                            stats = parsed
                            break
                    except json.JSONDecodeError:
                        continue

    if stats is None:
        log(f"  ⚠ 未能解析 stats (exit={result.returncode})")
        log(f"    stdout 末尾: {stdout[-300:] if stdout else '(空)'}")
        log(f"    stderr 末尾: {result.stderr.strip()[-300:]}")
        return None

    log(f"  本批完成: total={stats.get('total')} success={stats.get('success')} "
        f"failed={stats.get('failed')} skipped={stats.get('skipped')} "
        f"elapsed={stats.get('elapsed_seconds')}s exit={result.returncode}")
    return stats


def save_progress(progress: dict) -> None:
    PROGRESS_FILE.write_text(json.dumps(progress, ensure_ascii=False, indent=2))


def run_phase(
    phase_name: str,
    batch_args_template: list[str],
    batch_timeout: int,
    pending_kwargs: dict,
) -> bool:
    """跑一个阶段（主批次或超长批次）。返回 True 表示正常完成，False 表示异常退出。"""
    log(f"══════ 阶段: {phase_name} ══════")
    pending = count_pending(**pending_kwargs)
    log(f"阶段初始 pending: {pending}")
    if pending == 0:
        log("阶段无 pending，跳过")
        return True
    if pending < 0:
        log("查询失败，退出")
        return False

    crash_count = 0
    last_pending = pending
    stagnation = 0
    round_num = 0

    while True:
        round_num += 1
        pending_before = count_pending(**pending_kwargs)
        if pending_before <= 0:
            log(f"阶段 {phase_name} 完成（pending=0）")
            return True

        log(f"── 轮次 {round_num} | 剩余 pending: {pending_before} ──")
        stats = run_one_batch(batch_args_template, batch_timeout)

        if stats is None:
            crash_count += 1
            log(f"  连续崩溃计数: {crash_count}/{MAX_CRASH_RETRIES}")
            if crash_count >= MAX_CRASH_RETRIES:
                log(f"  ✗ 连续 {MAX_CRASH_RETRIES} 次崩溃，放弃此阶段")
                return False
            log(f"  退避 {CRASH_BACKOFF_SECONDS}s 后重试")
            time.sleep(CRASH_BACKOFF_SECONDS)
            continue
        crash_count = 0

        pending_after = count_pending(**pending_kwargs)
        log(f"  pending: {pending_before} → {pending_after} (下降 {pending_before - max(pending_after, 0)})")

        # 死循环保护：pending 连续多轮不下降
        if pending_after >= last_pending and pending_after > 0:
            stagnation += 1
            log(f"  ⚠ pending 未下降（连续 {stagnation}/{STAGNATION_ROUNDS}）")
            if stagnation >= STAGNATION_ROUNDS:
                # 检查是否本批有进展（success+skipped>0 说明在工作，只是失败太多抵消了）
                if stats.get("success", 0) + stats.get("skipped", 0) == 0:
                    log(f"  ✗ 死循环保护：pending 连续 {STAGNATION_ROUNDS} 轮不下降且无成功，退出")
                    return False
                log(f"  本批有进展（success+skipped>0），继续")
                stagnation = 0
        else:
            stagnation = 0
        last_pending = pending_after

        save_progress({
            "phase": phase_name,
            "round": round_num,
            "pending_before": pending_before,
            "pending_after": pending_after,
            "last_stats": stats,
            "timestamp": datetime.now().isoformat(),
        })

        time.sleep(INTER_BATCH_SLEEP)

    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--lookback-hours", type=int, default=DEFAULT_LOOKBACK_HOURS)
    parser.add_argument("--max-len-main", type=int, default=DEFAULT_MAX_LEN_MAIN, help="主批次内容长度上限")
    parser.add_argument("--min-len-long", type=int, default=DEFAULT_MIN_LEN_LONG, help="超长批次内容长度下限")
    parser.add_argument("--skip-main", action="store_true", help="跳过主批次，只跑超长批次")
    parser.add_argument("--skip-long", action="store_true", help="跳过超长批次，只跑主批次")
    args = parser.parse_args()

    log(f"预处理回填 daemon 启动 (pid={os.getpid()})")
    log(f"  batch_size={args.batch_size} lookback_hours={args.lookback_hours}")
    log(f"  主批次 max_len={args.max_len_main}  超长批次 min_len={args.min_len_long}")

    # ── 阶段 1：主批次（中短内容）──
    if not args.skip_main:
        main_args = [
            "--max-items", str(args.batch_size),
            "--lookback-hours", str(args.lookback_hours),
            "--max-len", str(args.max_len_main),
        ]
        ok = run_phase(
            "主批次 (中短内容)",
            main_args,
            DEFAULT_BATCH_TIMEOUT_MAIN,
            pending_kwargs={"max_len": args.max_len_main},
        )
        if not ok:
            log("主批次异常退出，不继续超长批次")
            save_progress({"phase": "main", "status": "failed", "timestamp": datetime.now().isoformat()})
            sys.exit(1)

    # ── 阶段 2：超长内容批次 ──
    if not args.skip_long:
        long_args = [
            "--max-items", str(args.batch_size),
            "--lookback-hours", str(args.lookback_hours),
            "--min-len", str(args.min_len_long),
        ]
        ok = run_phase(
            "超长内容批次",
            long_args,
            DEFAULT_BATCH_TIMEOUT_LONG,
            pending_kwargs={"min_len": args.min_len_long},
        )
        if not ok:
            log("超长批次异常退出")
            save_progress({"phase": "long", "status": "failed", "timestamp": datetime.now().isoformat()})
            sys.exit(1)

    # ── 最终核验 ──
    total_remaining = count_pending()
    log(f"══════ daemon 完成 ══════")
    log(f"全局剩余 pending: {total_remaining}")
    save_progress({
        "phase": "done",
        "total_remaining": total_remaining,
        "timestamp": datetime.now().isoformat(),
    })
    if total_remaining < 50:
        log("✅ 达标（<50，只剩无法处理的硬骨头）")
    else:
        log(f"⚠ 仍有 {total_remaining} 条 pending 未处理，建议检查日志")


if __name__ == "__main__":
    main()
