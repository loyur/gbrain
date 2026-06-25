#!/usr/bin/env python3
"""Unified scoring feedback cron — 17:00 串行三步：PnL校准→评分IC验证→verified_score计算。

执行流程：
  Step 1 — PnL 校准回填 actual_pnl_pct
  Step 2 — 评分 IC/分档验证 + 调参建议落地
  Step 3 — verified_score 批量计算

约束：
  - 所有 import 在函数内部延迟导入，避免顶层 import 失败
  - 不自动修改任何评分参数或策略参数
  - 写入 validation 表使用公共 psycopg 连接，不依赖 HindsightStore
"""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))


def _step_pnl_calibration() -> dict:
    """Step 1: PnL 校准回填 — 填补 stock_pnl_score_calibration 的 actual_pnl_pct。"""
    from skills.SupremeFormless.backtest.feedback_loop import run_pnl_calibration

    result = run_pnl_calibration()
    if result.get("status") == "ok":
        cal = result.get("calibration") or {}
        summary = (
            f"filled_from_cycle={cal.get('filled_from_cycle', 0)}, "
            f"filled_forward_5d={cal.get('filled_forward_5d', 0)}, "
            f"filled_forward_20d={cal.get('filled_forward_20d', 0)}, "
            f"unfilled={cal.get('unfilled', 0)}"
        )
        return {"status": "ok", "summary": summary, "data": cal}
    return {"status": "error", "summary": str(result.get("error", "unknown error")), "data": result}


def _step_scoring_feedback() -> dict:
    """Step 2: 评分 IC/分档验证 + 调参建议落地。

    1. 调用 run_scoring_feedback 对所有评分模块做 IC/分档验证
    2. 用 get_optimization_report 生成 Markdown 报告
    3. 用 apply_suggestions 将建议写入 validation 表
    """
    from skills.SupremeFormless.backtest.feedback_loop import (
        apply_suggestions,
        get_optimization_report,
        run_scoring_feedback,
    )

    result = run_scoring_feedback()
    if result.get("status") != "ok":
        return {
            "status": "error",
            "summary": str(result.get("error", "run_scoring_feedback failed")),
            "data": result,
            "report": "",
            "suggestions_written": 0,
        }

    # 生成 Markdown 报告
    report = get_optimization_report(result.get("full_feedback", {}))

    # 写入 validation 表
    apply_result = apply_suggestions(result)
    suggestions_written = 0
    if apply_result.get("status") == "ok":
        suggestions_written = int(apply_result.get("written", 0))

    full_feedback = result.get("full_feedback", {})
    module_count = full_feedback.get("module_count", 0)
    ok_count = full_feedback.get("ok_count", 0)

    summary = f"{ok_count}/{module_count} modules OK, {suggestions_written} suggestions written"
    return {
        "status": "ok",
        "summary": summary,
        "data": result,
        "report": report,
        "suggestions_written": suggestions_written,
    }


def _step_verified_score() -> dict:
    """Step 3: verified_score 批量计算。"""
    from skills.SupremeFormless.analysis.hindsight.score_calculator import (
        batch_calculate_scores,
    )

    result = batch_calculate_scores(min_validation_count=1)
    if result.get("status") == "ok":
        summary = (
            f"{result.get('processed', 0)} processed, "
            f"{result.get('ok', 0)} ok, "
            f"{result.get('skipped', 0)} skipped"
        )
        return {"status": "ok", "summary": summary, "data": result}
    return {"status": "error", "summary": str(result.get("error", "batch_calculate_scores failed")), "data": result}


def main() -> int:
    """执行三个步骤，每步独立 try/except，最后打印汇总报告。"""
    print("[scoring_feedback_cron] 开始执行评分反馈闭环 cron ...\n")

    # Step 1
    try:
        s1 = _step_pnl_calibration()
    except Exception as exc:
        s1 = {"status": "error", "summary": f"exception: {exc}"}
    s1_label = "ok" if s1.get("status") == "ok" else "FAILED"

    # Step 2
    try:
        s2 = _step_scoring_feedback()
    except Exception as exc:
        s2 = {"status": "error", "summary": f"exception: {exc}"}
    s2_label = "ok" if s2.get("status") == "ok" else "FAILED"

    # Step 3
    try:
        s3 = _step_verified_score()
    except Exception as exc:
        s3 = {"status": "error", "summary": f"exception: {exc}"}
    s3_label = "ok" if s3.get("status") == "ok" else "FAILED"

    # 汇总报告
    print()
    print("===== Scoring Feedback Loop Summary =====")
    print(f"Step 1 (PnL Calibration): {s1_label} — {s1.get('summary', 'N/A')}")
    print(f"Step 2 (Scoring Feedback): {s2_label} — {s2.get('summary', 'N/A')}")
    print(f"Step 3 (Verified Score): {s3_label} — {s3.get('summary', 'N/A')}")

    return 0 if all(s.get("status") == "ok" for s in [s1, s2, s3]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
