#!/usr/bin/env python3
"""回望闭环日报。"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.feedback import DecisionRecord, load_decisions
from skills.SupremeFormless.analysis.hindsight.gap_analyzer import analyze_gap
from skills.SupremeFormless.analysis.hindsight.outcome_tracker import track_outcomes
from skills.SupremeFormless.analysis.hindsight.strategy_evaluator import evaluate_strategy_performance
from skills.SupremeFormless.modules.operations.notify import send_feishu_message
from skills.SupremeFormless.core.settings import get_db_url

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("hindsight_cron")

DECISION_LOG_PATH = WORKSPACE_ROOT / "skills" / "SupremeFormless" / "data" / "feedback_decisions.jsonl"
REPORT_DIR = WORKSPACE_ROOT / "logs" / "supremeformless"
CURRENT_STOP_LOSS_PCT = 0.07
CURRENT_TRAIL_ACTIVATE_PCT = 0.10
CURRENT_TRAIL_DRAWDOWN_PCT = 0.06


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成回望日报")
    parser.add_argument(
        "--date",
        type=lambda s: datetime.strptime(s, "%Y-%m-%d").date(),
        help="指定交易日（YYYY-MM-DD），默认今天",
    )
    parser.add_argument("--skip-feishu", action="store_true", help="只生成文件，不推送飞书")
    return parser.parse_args()


def _safe_pct(value: Any) -> str:
    if value is None:
        return "N/A"
    return f"{float(value) * 100:.1f}%"


def _safe_number(value: Any, digits: int = 2, suffix: str = "") -> str:
    if value is None:
        return "N/A"
    return f"{float(value):.{digits}f}{suffix}"


def _load_records(trade_date: date) -> list[DecisionRecord]:
    records = load_decisions(DECISION_LOG_PATH)
    target = trade_date.isoformat()
    filtered = [record for record in records if record.trade_date == target]
    if not filtered:
        try:
            import psycopg
            from psycopg.rows import dict_row
            db_records = _load_records_from_db(trade_date)
            if db_records:
                logger.info("回退：从 hindsight 数据库读取 %d 条 claim 记录", len(db_records))
                return db_records
        except Exception:
            pass
    logger.info("读取决策记录: %d 条 (%s)", len(filtered), target)
    return filtered


def _load_records_from_db(trade_date: date, limit: int = 50) -> list[dict[str, Any]]:
    """从 hindsight 数据库读取记录（JSONL 为空时的 fallback）"""
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.id, c.ts_code, c.hypothesis, c.stage, c.status, c.created_at
                FROM hindsight.hindsight_claim c
                WHERE c.created_at::date = %s
                ORDER BY c.created_at DESC
                LIMIT %s
                """,
                (trade_date, limit),
            )
            cols = [desc[0] for desc in cur.description] if cur.description else []
            return [dict(zip(cols, row)) for row in cur.fetchall()]


def _build_gap_items(records: list[DecisionRecord], outcomes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    outcome_map = {str(item.get("decision_id")): item for item in outcomes}
    gap_items: list[dict[str, Any]] = []
    for record in records:
        outcome = outcome_map.get(record.decision_id)
        if not outcome:
            continue
        gap_items.append(analyze_gap(record, outcome))
    return gap_items


def _strategy_lines(name: str, metrics: dict[str, Any]) -> list[str]:
    lines = [f"### {name}"]
    if "correct" in metrics:
        lines.append(
            f"- 正确: {int(metrics.get('correct', 0))}, 错误: {int(metrics.get('wrong', 0))}, pending: {int(metrics.get('pending', 0))}"
        )
        lines.append(f"- 正确率: {_safe_pct(metrics.get('accuracy'))}")
    else:
        lines.append(
            "- 触发成功: {ok}, 误报: {false_alarm}, missed: {missed}".format(
                ok=int(metrics.get("triggered_as_expected", 0)),
                false_alarm=int(metrics.get("false_alarm", 0)),
                missed=int(metrics.get("missed", 0)),
            )
        )
    lines.append(f"- 评分: {_safe_number(metrics.get('score'))}")
    return lines


def _format_parameter_suggestions(suggestions: dict[str, Any]) -> list[str]:
    return [
        "## 🔧 参数建议（参考，不自动生效）",
        f"- 建议止损幅度: -{_safe_number(float(suggestions.get('stop_loss_pct', 0)) * 100, 1, '%')}（当前 -{CURRENT_STOP_LOSS_PCT * 100:.1f}%）",
        f"- 建议追踪激活: +{_safe_number(float(suggestions.get('trail_activate_pct', 0)) * 100, 1, '%')}（当前 +{CURRENT_TRAIL_ACTIVATE_PCT * 100:.1f}%）",
        f"- 建议追踪回撤: {_safe_number(float(suggestions.get('trail_drawdown_pct', 0)) * 100, 1, '%')}（当前 {CURRENT_TRAIL_DRAWDOWN_PCT * 100:.1f}%）",
        f"- 建议单笔仓位: {_safe_number(float(suggestions.get('position_size_pct', 0)) * 100, 1, '%')}",
    ]


def format_feedback_report(
    trade_date: date,
    performance: dict[str, Any],
    gap_items: list[dict[str, Any]],
    records: list[DecisionRecord],
) -> str:
    strategies = performance.get("by_strategy_type", {})
    parameter_suggestions = performance.get("parameter_suggestions", {})
    capital = performance.get("capital_management", {})
    avg_slippage_values = [
        abs(float(item["price_gap_pct"])) for item in gap_items if item.get("price_gap_pct") is not None
    ]
    avg_slippage = sum(avg_slippage_values) / len(avg_slippage_values) if avg_slippage_values else None

    entry = strategies.get("entry", {})
    stop_loss = strategies.get("stop_loss", {})

    entry_correct = int(entry.get("correct", 0))
    entry_wrong = int(entry.get("wrong", 0))
    stop_triggered = int(stop_loss.get("triggered_as_expected", 0))
    stop_false_alarm = int(stop_loss.get("false_alarm", 0))
    stop_total = stop_triggered + stop_false_alarm

    lines = [
        f"# 回望评估日报: {trade_date.isoformat()}",
        "",
        "## 📊 综合评分",
        f"- 买入策略准确率: {_safe_pct(entry.get('accuracy'))} ({entry_correct}/{entry_correct + entry_wrong if entry_correct + entry_wrong else 0})",
        f"- 止损触发准确率: {_safe_pct((stop_triggered / stop_total) if stop_total else None)} ({stop_triggered}/{stop_total})",
        f"- 平均滑点: {_safe_number(avg_slippage, 2, '%')}",
        f"- 资金管理评分: {_safe_number(capital.get('score'))}",
        "",
        "## 💡 各策略表现",
    ]

    strategy_titles = {
        "entry": "entry（买入）",
        "stop_loss": "stop_loss（止损）",
        "trailing_stop": "trailing_stop（追踪止盈）",
        "profit_take": "profit_take（止盈）",
    }
    for key in ("entry", "stop_loss", "trailing_stop", "profit_take"):
        lines.extend(_strategy_lines(strategy_titles[key], strategies.get(key, {})))
        lines.append("")

    lines.extend(_format_parameter_suggestions(parameter_suggestions))
    lines.append("")
    lines.append("## 🧾 附注")
    lines.append(f"- 决策样本数: {len(records)}")
    lines.append(f"- 平均成交比例: {_safe_number(capital.get('avg_fill_ratio'), 2)}")
    lines.append(f"- 超配次数: {int(capital.get('oversize_count', 0))}，低配次数: {int(capital.get('undersize_count', 0))}")
    return "\n".join(lines)


def write_report(report: str, trade_date: date) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"hindsight_report_{trade_date.isoformat()}.md"
    path.write_text(report, encoding="utf-8")
    logger.info("回望报告已写入: %s", path)
    return path


def main() -> int:
    args = parse_args()
    trade_date = args.date or date.today()

    records = _load_records(trade_date)
    if not records:
        report = f"# 回望评估日报: {trade_date.isoformat()}\n\n- 当日无决策记录，跳过回望评估。"
        write_report(report, trade_date)
        if not args.skip_feishu:
            send_feishu_message(report, title="SupremeFormless 回望日报")
        print(report)
        return 0

    outcomes = track_outcomes(records, as_of_date=trade_date.isoformat())
    gap_items = _build_gap_items(records, outcomes)
    performance = evaluate_strategy_performance(records, outcomes, gap_items)
    report = format_feedback_report(trade_date, performance, gap_items, records)
    write_report(report, trade_date)

    if not args.skip_feishu:
        ok = send_feishu_message(report, title="SupremeFormless 回望日报")
        if not ok:
            logger.warning("飞书发送失败，报告已落盘")

    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
