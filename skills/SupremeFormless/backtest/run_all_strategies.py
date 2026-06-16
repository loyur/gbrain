#!/usr/bin/env python3
"""
回望 — 三策略自动监控 Runner
每周日 22:00 运行，输出三策略合并分析报告
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from itertools import product
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

BACKTEST_ROOT = Path(__file__).resolve().parent
SUPREMEFORMLESS_ROOT = BACKTEST_ROOT.parent
SKILLS_ROOT = SUPREMEFORMLESS_ROOT.parent
WORKSPACE = SKILLS_ROOT.parent
SKILL_ROOT = BACKTEST_ROOT
REPORT_DIR = SKILL_ROOT / "reports"
sys.path.insert(0, str(WORKSPACE))

from skills.SupremeFormless.backtest.core.dependencies import require_pandas
from skills.SupremeFormless.modules.operations.stop_loss_config import (
    STOP_LOSS_CONFIG_PATH,
    load_stop_loss_config,
    write_stop_loss_config,
)
try:
    from skills.SupremeFormless.qmt.qmt_snapshot import calculate_cash_from_trade_records
except ImportError:  # 模拟盘(qmt)模块已退役，见 references/sim-trading-retired
    calculate_cash_from_trade_records = None  # type: ignore[assignment]

END_DATE = date.today()
START_DATE = END_DATE - timedelta(days=90)
QMT_STOP_CONFIG_PATH = STOP_LOSS_CONFIG_PATH
PARAM_CHANGELOG_PATH = REPORT_DIR / "param_changelog.md"
PARAM_SUGGESTION_WIN_RATE_DELTA = 0.03
PARAM_SUGGESTION_PL_RATIO_DELTA = 0.2
STOP_SWEEP_SECTION_TITLE = "### 止盈止损参数扫描"
PARAM_SUGGESTION_SECTION_TITLE = "## 参数优化建议"


pd = require_pandas("run_all_strategies")


def _connect_db():
    import psycopg
    from skills.SupremeFormless.core.settings import get_db_url

    return psycopg.connect(get_db_url(), row_factory=dict_row)


def _table_exists(conn, schema: str, table: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"{schema}.{table}",))
        row = cur.fetchone()
    return bool(row and (row.get("to_regclass") if isinstance(row, dict) else row[0]) is not None)


def _is_finite_number(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _fmt_pct(value: Any, digits: int = 1) -> str:
    return f"{float(value):.{digits}f}%" if _is_finite_number(value) else "N/A"


def _fmt_ratio(value: Any, digits: int = 0) -> str:
    return f"{float(value) * 100:.{digits}f}%" if _is_finite_number(value) else "N/A"


def _fmt_num(value: Any, digits: int = 2) -> str:
    return f"{float(value):.{digits}f}" if _is_finite_number(value) else "N/A"


def _parse_pct_value(text: Any, *, divide_by_100: bool = False) -> float | None:
    if text is None:
        return None
    normalized = str(text).strip().replace("+", "")
    if not normalized or normalized.upper() == "N/A":
        return None
    if normalized in {"∞", "inf", "Inf", "INF"}:
        return float("inf")
    if normalized.endswith("%"):
        try:
            value = float(normalized[:-1])
        except ValueError:
            return None
        return value / 100.0 if divide_by_100 else value
    try:
        return float(normalized)
    except ValueError:
        return None


def _load_current_stop_params() -> dict[str, float]:
    return load_stop_loss_config()


def _with_param_aliases(params: dict[str, Any]) -> dict[str, Any]:
    payload = dict(params)
    hard_stop_pct = float(payload.get("hard_stop_pct") or 0.0)
    trail_activate_pct = float(payload.get("trail_activate_pct") or 0.0)
    trail_drawdown_pct = float(payload.get("trail_drawdown_pct") or 0.0)
    payload.update(
        {
            "stop_loss": -hard_stop_pct,
            "trailing_activate": trail_activate_pct,
            "trailing_drawdown": -trail_drawdown_pct,
        }
    )
    return payload


def _build_stop_param_grid(current_params: dict[str, float]) -> list[dict[str, float]]:
    grids = {
        "hard_stop_pct": {0.05, 0.07, 0.09, round(float(current_params.get("hard_stop_pct", 0.07)), 4)},
        "trail_activate_pct": {0.05, 0.08, 0.10, round(float(current_params.get("trail_activate_pct", 0.10)), 4)},
        "trail_drawdown_pct": {0.03, 0.05, 0.06, round(float(current_params.get("trail_drawdown_pct", 0.06)), 4)},
    }
    return [
        {
            "hard_stop_pct": hard_stop_pct,
            "trail_activate_pct": trail_activate_pct,
            "trail_drawdown_pct": trail_drawdown_pct,
        }
        for hard_stop_pct, trail_activate_pct, trail_drawdown_pct in product(
            sorted(grids["hard_stop_pct"]),
            sorted(grids["trail_activate_pct"]),
            sorted(grids["trail_drawdown_pct"]),
        )
    ]


def _calc_profit_loss_ratio(values: Any) -> float | None:
    series = pd.to_numeric(values, errors="coerce").dropna()
    if series.empty:
        return None
    profits = series[series > 0]
    losses = series[series < 0]
    if losses.empty:
        return float("inf") if not profits.empty else 0.0
    if profits.empty:
        return 0.0
    return abs(float(profits.mean()) / float(losses.mean()))


def _calc_simulated_return_pct(row: dict[str, Any]) -> float | None:
    entry_price = float(row.get("entry_price") or 0.0)
    if entry_price <= 0:
        return None
    exit_price = row.get("trigger_price") if _is_finite_number(row.get("trigger_price")) else row.get("mark_price")
    if not _is_finite_number(exit_price):
        return None
    return (float(exit_price) / entry_price - 1.0) * 100.0


def _evaluate_stop_param_candidates(lots_df, price_df, holdings_df, current_params: dict[str, float]) -> list[dict[str, Any]]:
    try:
        from skills.SupremeFormless.qmt.strategies.stop_loss_profit import StopLossProfitStrategy
    except ImportError:  # 模拟盘(qmt)模块已退役
        return []

    if lots_df.empty or price_df.empty:
        return []

    candidates: list[dict[str, Any]] = []
    for params in _build_stop_param_grid(current_params):
        stop_strategy = StopLossProfitStrategy(**params)
        analysis_df = _analyze_buy_lots(lots_df, price_df, holdings_df, stop_strategy)
        if analysis_df.empty:
            continue

        analysis_df = analysis_df.copy()
        analysis_df["simulated_return_pct"] = analysis_df.apply(
            lambda row: _calc_simulated_return_pct(row.to_dict()),
            axis=1,
        )
        simulated = pd.to_numeric(analysis_df["simulated_return_pct"], errors="coerce").dropna()
        if simulated.empty:
            continue

        max_drawdown_sample = pd.to_numeric(analysis_df.get("max_drawdown_pct"), errors="coerce").dropna()
        candidate = {
            **params,
            "sample_count": int(len(simulated)),
            "win_rate": float((simulated > 0).mean()),
            "avg_return_pct": float(simulated.mean()),
            "median_return_pct": float(simulated.median()),
            "profit_loss_ratio": _calc_profit_loss_ratio(simulated),
            "median_max_drawdown_pct": float(max_drawdown_sample.median()) if not max_drawdown_sample.empty else None,
        }
        candidate["is_current"] = all(
            abs(float(candidate[key]) - float(current_params.get(key, 0.0))) < 1e-9
            for key in ("hard_stop_pct", "trail_activate_pct", "trail_drawdown_pct")
        )
        candidates.append(candidate)

    return sorted(
        candidates,
        key=lambda item: (
            float(item.get("avg_return_pct") or -9999),
            float(item.get("win_rate") or -1),
            float(item.get("profit_loss_ratio") or -1),
            float(item.get("median_max_drawdown_pct") or -9999),
            int(item.get("sample_count") or 0),
        ),
        reverse=True,
    )


def _render_stop_param_sweep_section(candidates: list[dict[str, Any]]) -> list[str]:
    lines = ["", STOP_SWEEP_SECTION_TITLE]
    if not candidates:
        lines += ["- 当前窗口缺少足够样本，未生成参数扫描结果", ""]
        return lines

    lines += [
        "| 标记 | 固定止损 | 追踪激活 | 追踪回撤 | 胜率 | 平均收益 | 中位收益 | 盈亏比 | 最大回撤中位数 | 样本数 |",
        "|------|---------|---------|---------|------|---------|---------|--------|----------------|--------|",
    ]
    for index, item in enumerate(candidates, start=1):
        tags = []
        if item.get("is_current"):
            tags.append("当前")
        if index == 1:
            tags.append("最佳")
        label = "/".join(tags) if tags else "候选"
        lines.append(
            "| {label} | -{hard:.1f}% | +{activate:.1f}% | -{drawdown:.1f}% | {win_rate} | {avg_return} | {median_return} | {pl_ratio} | {max_dd} | {sample_count} |".format(
                label=label,
                hard=float(item["hard_stop_pct"]) * 100,
                activate=float(item["trail_activate_pct"]) * 100,
                drawdown=float(item["trail_drawdown_pct"]) * 100,
                win_rate=_fmt_ratio(item.get("win_rate"), 1),
                avg_return=_fmt_pct(item.get("avg_return_pct"), 2),
                median_return=_fmt_pct(item.get("median_return_pct"), 2),
                pl_ratio="∞" if item.get("profit_loss_ratio") == float("inf") else _fmt_num(item.get("profit_loss_ratio"), 2),
                max_dd=_fmt_pct(item.get("median_max_drawdown_pct"), 2),
                sample_count=int(item.get("sample_count") or 0),
            )
        )
    return lines


def _parse_markdown_table(section_text: str) -> list[dict[str, str]]:
    rows = [line.strip() for line in section_text.splitlines() if line.strip().startswith("|")]
    if len(rows) < 3:
        return []

    headers = [cell.strip() for cell in rows[0].strip("|").split("|")]
    parsed_rows: list[dict[str, str]] = []
    for row in rows[2:]:
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        if len(cells) != len(headers):
            continue
        parsed_rows.append(dict(zip(headers, cells)))
    return parsed_rows


def _parse_best_params(report_text: str) -> dict[str, Any]:
    pattern = rf"{re.escape(STOP_SWEEP_SECTION_TITLE)}\n(?P<body>.*?)(?:\n### |\n## |\n---|\Z)"
    match = re.search(pattern, report_text, flags=re.S)
    if not match:
        return {}

    candidates: list[dict[str, Any]] = []
    current_metrics: dict[str, Any] | None = None
    for row in _parse_markdown_table(match.group("body")):
        hard_stop_pct = _parse_pct_value(row.get("固定止损"), divide_by_100=True)
        trail_activate_pct = _parse_pct_value(row.get("追踪激活"), divide_by_100=True)
        trail_drawdown_pct = _parse_pct_value(row.get("追踪回撤"), divide_by_100=True)
        if hard_stop_pct is None or trail_activate_pct is None or trail_drawdown_pct is None:
            continue

        candidate = {
            "label": row.get("标记", ""),
            "hard_stop_pct": abs(hard_stop_pct),
            "trail_activate_pct": abs(trail_activate_pct),
            "trail_drawdown_pct": abs(trail_drawdown_pct),
            "win_rate": _parse_pct_value(row.get("胜率"), divide_by_100=True),
            "avg_return_pct": _parse_pct_value(row.get("平均收益")),
            "median_return_pct": _parse_pct_value(row.get("中位收益")),
            "profit_loss_ratio": _parse_pct_value(row.get("盈亏比")),
            "median_max_drawdown_pct": _parse_pct_value(row.get("最大回撤中位数")),
            "sample_count": int(float(row.get("样本数", 0) or 0)),
        }
        candidates.append(candidate)
        if "当前" in candidate["label"]:
            current_metrics = candidate

    if not candidates:
        return {}

    best_metrics = sorted(
        candidates,
        key=lambda item: (
            float(item.get("avg_return_pct") or -9999),
            float(item.get("win_rate") or -1),
            float(item.get("profit_loss_ratio") or -1),
            float(item.get("median_max_drawdown_pct") or -9999),
            int(item.get("sample_count") or 0),
        ),
        reverse=True,
    )[0]
    payload = _with_param_aliases(best_metrics)
    payload["best_metrics"] = best_metrics
    payload["current_metrics"] = current_metrics or {}
    payload["candidates"] = candidates
    return payload


def _check_param_improvement(old_params: dict[str, Any], new_params: dict[str, Any], report_metrics: dict[str, Any]) -> bool:
    if not old_params or not new_params:
        return False
    if all(
        abs(float(old_params.get(key, 0.0)) - float(new_params.get(key, 0.0))) < 1e-9
        for key in ("hard_stop_pct", "trail_activate_pct", "trail_drawdown_pct")
    ):
        return False

    current_metrics = report_metrics.get("current_metrics") or {}
    best_metrics = report_metrics.get("best_metrics") or report_metrics
    win_rate_delta = float(best_metrics.get("win_rate") or 0.0) - float(current_metrics.get("win_rate") or 0.0)
    pl_ratio_delta = float(best_metrics.get("profit_loss_ratio") or 0.0) - float(current_metrics.get("profit_loss_ratio") or 0.0)
    avg_return_delta = float(best_metrics.get("avg_return_pct") or 0.0) - float(current_metrics.get("avg_return_pct") or 0.0)
    return avg_return_delta >= 0 and (
        win_rate_delta > PARAM_SUGGESTION_WIN_RATE_DELTA or pl_ratio_delta > PARAM_SUGGESTION_PL_RATIO_DELTA
    )


def _append_param_changelog(entry: dict[str, Any]) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not PARAM_CHANGELOG_PATH.exists():
        PARAM_CHANGELOG_PATH.write_text("# 参数采纳日志\n\n", encoding="utf-8")
    with PARAM_CHANGELOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(
            f"## {entry.get('date', END_DATE.isoformat())}\n"
            f"- 当前参数: {json.dumps(entry.get('old_params', {}), ensure_ascii=False)}\n"
            f"- 采纳参数: {json.dumps(entry.get('new_params', {}), ensure_ascii=False)}\n"
            f"- 依据: {json.dumps(entry.get('metrics', {}), ensure_ascii=False)}\n\n"
        )


def _update_strategy_params(best_params: dict[str, Any]) -> bool:
    if not best_params:
        return False

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    suggestion_path = REPORT_DIR / f"{END_DATE.strftime('%Y%m%d')}_param_suggestion.json"
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "target_file": str(QMT_STOP_CONFIG_PATH),
        "current_params": best_params.get("current_params_payload", {}),
        "suggested_params": {
            "hard_stop_pct": best_params.get("hard_stop_pct"),
            "trail_activate_pct": best_params.get("trail_activate_pct"),
            "trail_drawdown_pct": best_params.get("trail_drawdown_pct"),
            "stop_loss": best_params.get("stop_loss"),
            "trailing_activate": best_params.get("trailing_activate"),
            "trailing_drawdown": best_params.get("trailing_drawdown"),
        },
        "best_metrics": best_params.get("best_metrics", {}),
        "current_metrics": best_params.get("current_metrics", {}),
        "improvement_gate_passed": bool(best_params.get("should_update")),
        "safety": {
            "auto_apply": True,
            "manual_confirmation_required": False,
            "param_changelog": str(PARAM_CHANGELOG_PATH),
        },
    }
    applied_config = write_stop_loss_config(
        payload["suggested_params"],
        config_path=QMT_STOP_CONFIG_PATH,
        source="backtest_param_suggestion",
        updated_by="run_all_strategies",
        extra={
            "suggestion_report": str(suggestion_path),
            "improvement_gate_passed": payload["improvement_gate_passed"],
        },
    )
    payload["applied_config"] = {
        "path": str(QMT_STOP_CONFIG_PATH),
        "params": {
            "hard_stop_pct": applied_config["hard_stop_pct"],
            "trail_activate_pct": applied_config["trail_activate_pct"],
            "trail_drawdown_pct": applied_config["trail_drawdown_pct"],
        },
        "updated_at": applied_config.get("updated_at"),
    }
    suggestion_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _append_param_changelog(
        {
            "old_params": payload["current_params"],
            "new_params": payload["applied_config"]["params"],
            "metrics": {
                "best_metrics": payload.get("best_metrics", {}),
                "current_metrics": payload.get("current_metrics", {}),
                "improvement_gate_passed": payload["improvement_gate_passed"],
                "auto_apply": True,
            },
        }
    )
    best_params["suggestion_path"] = str(suggestion_path)
    best_params["applied_config_path"] = str(QMT_STOP_CONFIG_PATH)
    return True


def _append_param_suggestion_section(report_text: str, suggestion: dict[str, Any], current_params: dict[str, Any]) -> str:
    lines = [report_text, "", PARAM_SUGGESTION_SECTION_TITLE]
    if not suggestion:
        lines += ["", "- 未从报告中解析出有效参数扫描结果，未生成建议。", "- 安全机制: 保持只读，不自动覆盖交易策略文件。"]
        return "\n".join(lines)

    suggestion_path = suggestion.get("suggestion_path")
    should_update = bool(suggestion.get("should_update"))
    best_metrics = suggestion.get("best_metrics") or {}
    current_metrics = suggestion.get("current_metrics") or {}

    lines += [
        "",
        f"- 建议文件: `{suggestion_path}`" if suggestion_path else "- 建议文件: 未生成",
        f"- 自动落盘: 已写入共享参数源 `{suggestion.get('applied_config_path') or QMT_STOP_CONFIG_PATH}`",
        f"- 采纳门槛: 保留记录字段；主公已授权回望建议无需人工确认，出建议即自动采纳",
        f"- 本次结论: {'✅ 达到原门槛并已自动采纳' if should_update else '✅ 已自动采纳最佳候选参数（未再等待人工确认）'}",
        "",
        "| 参数 | 当前值 | 建议值 |",
        "|------|--------|--------|",
        f"| 固定止损 | -{float(current_params.get('hard_stop_pct', 0.0)) * 100:.1f}% | -{float(suggestion.get('hard_stop_pct', 0.0)) * 100:.1f}% |",
        f"| 追踪止盈激活 | +{float(current_params.get('trail_activate_pct', 0.0)) * 100:.1f}% | +{float(suggestion.get('trail_activate_pct', 0.0)) * 100:.1f}% |",
        f"| 追踪止盈回撤 | -{float(current_params.get('trail_drawdown_pct', 0.0)) * 100:.1f}% | -{float(suggestion.get('trail_drawdown_pct', 0.0)) * 100:.1f}% |",
        "",
        "| 指标 | 当前参数 | 建议参数 |",
        "|------|----------|----------|",
        f"| 胜率 | {_fmt_ratio(current_metrics.get('win_rate'), 1)} | {_fmt_ratio(best_metrics.get('win_rate'), 1)} |",
        f"| 平均收益 | {_fmt_pct(current_metrics.get('avg_return_pct'), 2)} | {_fmt_pct(best_metrics.get('avg_return_pct'), 2)} |",
        f"| 盈亏比 | {'∞' if current_metrics.get('profit_loss_ratio') == float('inf') else _fmt_num(current_metrics.get('profit_loss_ratio'), 2)} | {'∞' if best_metrics.get('profit_loss_ratio') == float('inf') else _fmt_num(best_metrics.get('profit_loss_ratio'), 2)} |",
        f"| 最大回撤中位数 | {_fmt_pct(current_metrics.get('median_max_drawdown_pct'), 2)} | {_fmt_pct(best_metrics.get('median_max_drawdown_pct'), 2)} |",
        "",
        f"- 变更日志: 已记录到 `{PARAM_CHANGELOG_PATH}`",
    ]
    return "\n".join(lines)


def _get_table_columns(conn, schema: str, table: str) -> set[str]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema, table),
        )
        return {str(row.get("column_name")) for row in cur.fetchall()}


def _fetch_trade_lots(conn):
    columns = _get_table_columns(conn, "public", "stock_trades")
    quantity_col = "quantity" if "quantity" in columns else ("shares" if "shares" in columns else None)
    if quantity_col is None:
        return pd.DataFrame()

    code_candidates = []
    if "ts_code" in columns:
        code_candidates.append("NULLIF(ts_code, '')")
    if "code" in columns:
        code_candidates.append("NULLIF(code, '')")
    if not code_candidates:
        return pd.DataFrame()

    code_expr = f"COALESCE({', '.join(code_candidates)})"
    name_expr = f"COALESCE(NULLIF(name, ''), {code_expr})" if "name" in columns else code_expr

    time_cols = [col for col in ("trade_date", "created_at") if col in columns]
    if not time_cols:
        return pd.DataFrame()
    time_expr = f"COALESCE({', '.join(time_cols)})" if len(time_cols) > 1 else time_cols[0]

    query = f"""
        SELECT
            id,
            {code_expr} AS ts_code,
            split_part({code_expr}, '.', 1) AS base_code,
            {name_expr} AS name,
            COALESCE(trade_type, '') AS trade_type,
            COALESCE({quantity_col}, 0)::int AS shares,
            COALESCE(price, 0)::float AS price,
            {time_expr} AS trade_time
        FROM public.stock_trades
        WHERE {time_expr} IS NOT NULL
          AND {time_expr}::date <= %s::date
          AND COALESCE(trade_type, '') IN ('买入', '卖出')
        ORDER BY split_part({code_expr}, '.', 1), {time_expr}, id
    """

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, (END_DATE.isoformat(),))
        trades = cur.fetchall()

    open_lots: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
    tracked_lots: list[dict[str, Any]] = []

    for row in trades:
        trade_time = row.get("trade_time")
        trade_day = trade_time.date() if trade_time else None
        shares = int(row.get("shares") or 0)
        price = float(row.get("price") or 0.0)
        base_code = str(row.get("base_code") or "").strip()
        ts_code = str(row.get("ts_code") or "").strip()
        trade_type = str(row.get("trade_type") or "").strip()

        if not trade_day or not base_code or shares <= 0 or price <= 0:
            continue

        if trade_type == "买入":
            lot = {
                "buy_id": int(row.get("id") or 0),
                "ts_code": ts_code,
                "base_code": base_code,
                "name": row.get("name") or ts_code or base_code,
                "entry_time": trade_time,
                "entry_date": trade_day,
                "entry_price": price,
                "shares": shares,
                "remaining_shares": shares,
                "matched_sell_amount": 0.0,
                "matched_sell_shares": 0,
                "exit_time": None,
                "exit_price": None,
            }
            open_lots[base_code].append(lot)
            if START_DATE <= trade_day <= END_DATE:
                tracked_lots.append(lot)
            continue

        if trade_type != "卖出":
            continue

        remaining_sell = shares
        queue = open_lots[base_code]
        while remaining_sell > 0 and queue:
            lot = queue[0]
            matched = min(remaining_sell, int(lot["remaining_shares"]))
            if matched <= 0:
                queue.popleft()
                continue

            lot["remaining_shares"] -= matched
            lot["matched_sell_shares"] += matched
            lot["matched_sell_amount"] += matched * price
            remaining_sell -= matched

            if int(lot["remaining_shares"]) == 0:
                lot["exit_time"] = trade_time
                if int(lot["matched_sell_shares"]) > 0:
                    lot["exit_price"] = lot["matched_sell_amount"] / lot["matched_sell_shares"]
                queue.popleft()

    if not tracked_lots:
        return pd.DataFrame()

    lots_df = pd.DataFrame(tracked_lots).copy()
    lots_df["exit_date"] = lots_df["exit_time"].map(lambda value: value.date() if value else None)
    lots_df["is_closed"] = lots_df["remaining_shares"].fillna(0).astype(int) == 0
    return lots_df


def _fetch_price_history(conn, base_codes: list[str], start_date: date, end_date: date):
    if not base_codes:
        return pd.DataFrame()

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                split_part(ts_code, '.', 1) AS base_code,
                trade_date::date AS trade_date,
                open::float AS open,
                high::float AS high,
                low::float AS low,
                close::float AS close
            FROM public.stock_daily
            WHERE split_part(ts_code, '.', 1) = ANY(%s)
              AND trade_date::date BETWEEN %s::date AND %s::date
            ORDER BY split_part(ts_code, '.', 1), trade_date ASC
            """,
            (sorted(set(base_codes)), start_date.isoformat(), end_date.isoformat()),
        )
        rows = cur.fetchall()

    price_df = pd.DataFrame(rows)
    if price_df.empty:
        return price_df

    price_df["trade_date"] = pd.to_datetime(price_df["trade_date"]).dt.date
    for column in ("open", "high", "low", "close"):
        price_df[column] = pd.to_numeric(price_df[column], errors="coerce")
    return price_df


def _fetch_holdings_snapshot(conn):
    holdings_columns = _get_table_columns(conn, "public", "portfolio_holding")
    cash_columns = _get_table_columns(conn, "public", "portfolio_cash_balance")

    holdings_df = pd.DataFrame()
    if holdings_columns:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    ts_code,
                    split_part(ts_code, '.', 1) AS base_code,
                    COALESCE(NULLIF(name, ''), ts_code) AS name,
                    COALESCE(shares, 0)::int AS shares,
                    COALESCE(cost_price, 0)::float AS cost_price,
                    COALESCE(current_price, 0)::float AS current_price,
                    COALESCE(peak_price, 0)::float AS peak_price,
                    COALESCE(pnl_pct, 0)::float AS pnl_pct
                FROM public.portfolio_holding
                WHERE COALESCE(status, 'active') = 'active'
                  AND COALESCE(shares, 0) > 0
                ORDER BY ts_code ASC, buy_date DESC NULLS LAST, id DESC
                """
            )
            holdings_rows = cur.fetchall()
        holdings_df = pd.DataFrame(holdings_rows)

    cash_amount = 0.0
    if cash_columns:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COALESCE(cash_amount, 0)::float
                FROM public.portfolio_cash_balance
                WHERE ts_code = 'FUND_CASH'
                LIMIT 1
                """
            )
            row = cur.fetchone()
            if row:
                cash_amount = float(row[0]) if isinstance(row, tuple) else float(row.get('cash_amount', 0) or 0)
            else:
                cash_amount = 0.0

    return holdings_df, cash_amount


def _analyze_buy_lots(lots_df, price_df, holdings_df, stop_strategy):
    if lots_df.empty:
        return pd.DataFrame()

    prices_by_code = {
        code: group.sort_values("trade_date").reset_index(drop=True)
        for code, group in price_df.groupby("base_code")
    }

    holding_price_map = {}
    if not holdings_df.empty:
        for row in holdings_df.to_dict("records"):
            holding_price_map[str(row.get("base_code") or "")] = float(row.get("current_price") or 0.0)

    results: list[dict[str, Any]] = []
    for lot in lots_df.to_dict("records"):
        base_code = str(lot.get("base_code") or "")
        entry_price = float(lot.get("entry_price") or 0.0)
        if not base_code or entry_price <= 0:
            continue

        code_prices = prices_by_code.get(base_code)
        if code_prices is None or code_prices.empty:
            continue

        entry_date = lot["entry_date"]
        analysis_end_date = lot.get("exit_date") or END_DATE

        future_prices = code_prices[code_prices["trade_date"] > entry_date].reset_index(drop=True)
        active_path = future_prices[future_prices["trade_date"] <= analysis_end_date].reset_index(drop=True)

        metrics: dict[str, Any] = {
            **lot,
            "ret_10d": None,
            "ret_20d": None,
            "ret_30d": None,
            "trigger_type": None,
            "trigger_date": None,
            "trigger_price": None,
            "max_gain_pct": None,
            "max_drawdown_pct": None,
            "mark_price": None,
            "actual_return_pct": None,
        }

        for horizon in (10, 20, 30):
            if len(future_prices) >= horizon:
                target_close = float(future_prices.iloc[horizon - 1]["close"] or 0.0)
                if target_close > 0:
                    metrics[f"ret_{horizon}d"] = (target_close / entry_price - 1.0) * 100.0

        if not active_path.empty:
            max_high = pd.to_numeric(active_path["high"], errors="coerce").dropna()
            min_low = pd.to_numeric(active_path["low"], errors="coerce").dropna()
            if not max_high.empty:
                metrics["max_gain_pct"] = (float(max_high.max()) / entry_price - 1.0) * 100.0
            if not min_low.empty:
                metrics["max_drawdown_pct"] = (float(min_low.min()) / entry_price - 1.0) * 100.0

            hard_stop_price = entry_price * (1.0 - stop_strategy.hard_stop_pct)
            peak_high = entry_price
            for _, row in active_path.iterrows():
                day_high = float(row.get("high") or row.get("close") or 0.0)
                day_low = float(row.get("low") or row.get("close") or 0.0)
                if day_high > peak_high:
                    peak_high = day_high

                if day_low > 0 and day_low <= hard_stop_price:
                    metrics["trigger_type"] = "hard_stop"
                    metrics["trigger_date"] = row["trade_date"]
                    metrics["trigger_price"] = hard_stop_price
                    break

                if peak_high >= entry_price * (1.0 + stop_strategy.trail_activate_pct):
                    trail_stop_price = max(entry_price, peak_high * (1.0 - stop_strategy.trail_drawdown_pct))
                    if day_low > 0 and day_low <= trail_stop_price:
                        metrics["trigger_type"] = "trail_stop"
                        metrics["trigger_date"] = row["trade_date"]
                        metrics["trigger_price"] = trail_stop_price
                        break

        if lot.get("is_closed") and _is_finite_number(lot.get("exit_price")):
            mark_price = float(lot["exit_price"])
        else:
            latest_price = float(holding_price_map.get(base_code) or 0.0)
            if latest_price <= 0 and not code_prices.empty:
                latest_price = float(code_prices.iloc[-1]["close"] or 0.0)
            mark_price = latest_price if latest_price > 0 else None

        if _is_finite_number(mark_price):
            metrics["mark_price"] = float(mark_price)
            metrics["actual_return_pct"] = (float(mark_price) / entry_price - 1.0) * 100.0

        results.append(metrics)

    return pd.DataFrame(results)


def _summarize_return(df, column: str) -> dict[str, Any] | None:
    if df.empty or column not in df.columns:
        return None
    sample = pd.to_numeric(df[column], errors="coerce").dropna()
    if sample.empty:
        return None
    return {
        "count": int(len(sample)),
        "win_rate": float((sample > 0).mean()),
        "avg_return": float(sample.mean()),
        "median_return": float(sample.median()),
    }


def _write_report(report_text: str) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORT_DIR / f"{datetime.now().strftime('%Y%m%d')}_report.md"
    report_path.write_text(report_text, encoding="utf-8")
    return report_path


def _build_hermes_summary(report_text: str, report_path: Path) -> str:
    summary_lines = report_text.splitlines()[:20]
    summary = "\n".join(summary_lines).strip()
    return "\n".join(
        [
            "==== Hermes Cron Summary ====",
            "任务: 回望-三策略自动监控",
            "状态: success",
            f"报告日期: {END_DATE.isoformat()}",
            "关键数据:",
            summary or "（报告为空）",
            "",
            f"完整报告路径: {report_path.resolve()}",
        ]
    )


def _print_hermes_summary(report_text: str, report_path: Path) -> None:
    print(_build_hermes_summary(report_text, report_path))


def run():
    lines = [
        "# 回望 — 三策略自动监控报告",
        "",
        f"**分析区间**: {START_DATE.isoformat()} ~ {END_DATE.isoformat()}（近90天）",
        "",
    ]
    lots_df = pd.DataFrame()
    price_df = pd.DataFrame()
    holdings_df = pd.DataFrame()
    analysis_df = pd.DataFrame()
    cash_amount = 0.0

    # --- 1. 评分验证 ---
    try:
        from skills.SupremeFormless.backtest.core.data_fetcher import fetch_pool_and_prices
        from skills.SupremeFormless.backtest.strategies.score_validate import calculate_ic, calculate_quantile_win_rate

        with _connect_db() as conn:
            df = fetch_pool_and_prices(conn, START_DATE.isoformat(), END_DATE.isoformat(), [10, 20, 30])

        if df is not None and len(df) > 0:
            valid_10 = int(pd.to_numeric(df.get("ret_10d"), errors="coerce").notna().sum())
            valid_20 = int(pd.to_numeric(df.get("ret_20d"), errors="coerce").notna().sum())
            latest_entry = df["entry_date"].max()
            earliest_entry = df["entry_date"].min()

            lines += [
                "## 1. 评分验证策略",
                f"- 入池样本: {len(df)} 只",
                f"- 入池日期覆盖: {earliest_entry} ~ {latest_entry}",
                f"- 有效10日收益样本: {valid_10} 只",
                f"- 有效20日收益样本: {valid_20} 只",
            ]

            if valid_10 >= 5:
                ic_10 = calculate_ic(df, "total_score", "ret_10d")
                q10 = calculate_quantile_win_rate(df, "total_score", "ret_10d")
                lines.append(f"- IC(10日): {_fmt_num(ic_10, 4)}")
                lines += [
                    "",
                    "### 分档胜率（10日）",
                    "| 评分区间 | 样本数 | 胜率 | 平均涨幅 |",
                    "|------|------|------|---------|",
                ]
                for _, row in q10.iterrows():
                    avg_return = row.get("avg_return")
                    lines.append(
                        f"| {row.get('bin', '')} | {int(row.get('count', 0) or 0)} | "
                        f"{_fmt_ratio(row.get('win_rate'), 0)} | {_fmt_pct(avg_return, 1)} |"
                    )
            else:
                lines.append("- 10日窗口尚未形成足够样本，暂不输出 IC")

            if valid_20 >= 5:
                ic_20 = calculate_ic(df, "total_score", "ret_20d")
                lines.append(f"- IC(20日): {_fmt_num(ic_20, 4)}")
            else:
                lines.append("- 20日窗口尚未形成足够样本，暂不输出 IC")

            if valid_10 >= 5:
                verdict = "✅ 评分与后续收益存在可用相关性" if _is_finite_number(ic_10) and float(ic_10) > 0.05 else "⚠️ 当前 10 日 IC 偏弱，评分预测能力一般"
            else:
                verdict = "⚠️ 最近入池过于集中，需等待观察窗走完再评价评分有效性"
            lines.append(f"\n**结论**: {verdict}")
        else:
            lines += ["## 1. 评分验证策略", "- 样本不足，暂无有效数据", ""]
    except Exception as e:
        lines += ["## 1. 评分验证策略", f"- ❌ 分析失败: {e}", ""]

    # --- 2. QMT买入策略 ---
    try:
        from skills.SupremeFormless.qmt.strategies.buy_strategy import BuyStrategy
        from skills.SupremeFormless.qmt.strategies.stop_loss_profit import StopLossProfitStrategy

        buy = BuyStrategy()
        stop = StopLossProfitStrategy()

        with _connect_db() as conn:
            lots_df = _fetch_trade_lots(conn)
            base_codes = sorted(set(lots_df["base_code"].astype(str))) if not lots_df.empty else []
            price_df = _fetch_price_history(conn, base_codes, START_DATE, END_DATE)
            holdings_df, cash_amount = _fetch_holdings_snapshot(conn)

        analysis_df = _analyze_buy_lots(lots_df, price_df, holdings_df, stop)

        lines += ["", "## 2. QMT买入策略"]
        if analysis_df.empty:
            lines += ["- 近90天无可分析的真实买入流水", "", "**结论**: ⚠️ 当前窗口内无样本，无法验证买入效果"]
        else:
            ret10 = _summarize_return(analysis_df, "ret_10d")
            ret20 = _summarize_return(analysis_df, "ret_20d")
            actual = _summarize_return(analysis_df, "actual_return_pct")
            closed_count = int(analysis_df["is_closed"].fillna(False).sum())
            open_count = int(len(analysis_df) - closed_count)
            unique_codes = int(analysis_df["base_code"].nunique())

            lines += [
                f"- 真实买入样本: {len(analysis_df)} 笔 / {unique_codes} 只股票",
                f"- 策略门槛: 趋势分 > {buy.trend_score_min}，盈亏分 > {buy.pnl_score_min}，bias_pct ≤ {buy.bias_pct_max}%",
                f"- 已平仓 / 仍持有: {closed_count} / {open_count}",
            ]

            if ret10:
                lines.append(
                    f"- 买入后10日: 胜率 {_fmt_ratio(ret10['win_rate'], 0)}，平均涨幅 {_fmt_pct(ret10['avg_return'], 1)}，中位数 {_fmt_pct(ret10['median_return'], 1)}"
                )
            else:
                lines.append("- 买入后10日: 样本不足")

            if ret20:
                lines.append(
                    f"- 买入后20日: 胜率 {_fmt_ratio(ret20['win_rate'], 0)}，平均涨幅 {_fmt_pct(ret20['avg_return'], 1)}，中位数 {_fmt_pct(ret20['median_return'], 1)}"
                )
            else:
                lines.append("- 买入后20日: 样本不足")

            if actual:
                lines.append(
                    f"- 按实际平仓/当前持仓估算: 胜率 {_fmt_ratio(actual['win_rate'], 0)}，平均收益 {_fmt_pct(actual['avg_return'], 1)}"
                )

            if ret10 and ret10["avg_return"] > 0 and ret10["win_rate"] >= 0.5:
                verdict = "✅ 真实买入样本在 10 日维度保持正收益倾向"
            else:
                verdict = "⚠️ 买入样本短期收益一般，需要继续优化选股和入场节奏"
            lines.append(f"\n**结论**: {verdict}")
    except Exception as e:
        lines += ["", "## 2. QMT买入策略", f"- ❌ 分析失败: {e}", ""]
        analysis_df = pd.DataFrame()
        holdings_df = pd.DataFrame()
        cash_amount = 0.0

    # --- 3. 止盈止损 + 资金管理 ---
    try:
        from skills.SupremeFormless.qmt.strategies.capital_management import CapitalManagement, ENV_POSITION_FACTORS
        from skills.SupremeFormless.qmt.strategies.stop_loss_profit import StopLossProfitStrategy

        stop = StopLossProfitStrategy()
        cap = CapitalManagement()

        with _connect_db() as conn:
            lines += ["", "## 3. 止盈止损 + 资金管理"]
            if analysis_df.empty:
                lines += ["- 近90天无可分析买入样本，无法估算止盈止损触发率", ""]
            else:
                trigger_counts = analysis_df["trigger_type"].fillna("none").value_counts().to_dict()
                total_samples = len(analysis_df)
                hard_stop_count = int(trigger_counts.get("hard_stop", 0))
                trail_stop_count = int(trigger_counts.get("trail_stop", 0))
                no_trigger_count = int(trigger_counts.get("none", 0))
                max_gain = _summarize_return(analysis_df, "max_gain_pct")
                max_dd = _summarize_return(analysis_df, "max_drawdown_pct")

                lines += [
                    f"- 固定止损线: -{stop.hard_stop_pct * 100:.0f}% ，追踪止盈激活: +{stop.trail_activate_pct * 100:.0f}% ，回撤止盈: -{stop.trail_drawdown_pct * 100:.0f}%",
                    f"- 模拟触发固定止损: {hard_stop_count}/{total_samples}（{_fmt_ratio(hard_stop_count / total_samples, 0)}）",
                    f"- 模拟触发追踪止盈: {trail_stop_count}/{total_samples}（{_fmt_ratio(trail_stop_count / total_samples, 0)}）",
                    f"- 到观察期末未触发: {no_trigger_count}/{total_samples}（{_fmt_ratio(no_trigger_count / total_samples, 0)}）",
                ]
                if max_gain:
                    lines.append(f"- 样本最大浮盈中位数: {_fmt_pct(max_gain['median_return'], 1)}")
                if max_dd:
                    lines.append(f"- 样本期间最大回撤中位数: {_fmt_pct(max_dd['median_return'], 1)}")

                current_params = {
                    "hard_stop_pct": float(stop.hard_stop_pct),
                    "trail_activate_pct": float(stop.trail_activate_pct),
                    "trail_drawdown_pct": float(stop.trail_drawdown_pct),
                }
                sweep_candidates = _evaluate_stop_param_candidates(lots_df, price_df, holdings_df, current_params)
                lines += _render_stop_param_sweep_section(sweep_candidates)

            # 实盘股票池（sf.live_trading_pool）— 模拟盘已退役，表不存在则跳过
            live_holdings_df = pd.DataFrame()
            live_cash = 0.0
            if _table_exists(conn, "sf", "live_trading_pool"):
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute("""
                        SELECT ts_code, name, filled_shares, cost_price, current_price
                        FROM sf.live_trading_pool
                        WHERE status = 'holding' AND COALESCE(filled_shares, 0) > 0
                    """)
                    live_rows = cur.fetchall()
                live_holdings_df = pd.DataFrame(live_rows) if live_rows else pd.DataFrame()

                if calculate_cash_from_trade_records is not None:
                    live_cash = calculate_cash_from_trade_records(conn)

        holdings_count = len(live_holdings_df) if not live_holdings_df.empty else 0
        positions_value = 0.0
        max_single_pct = 0.0
        lh = live_holdings_df.copy() if holdings_count > 0 else pd.DataFrame()
        if holdings_count > 0:
            lh["market_value"] = pd.to_numeric(lh["filled_shares"], errors="coerce").fillna(0) * pd.to_numeric(lh["current_price"], errors="coerce").fillna(0)
            positions_value = float(lh["market_value"].sum())
        total_asset = positions_value + live_cash
        if holdings_count > 0 and total_asset > 0:
            max_single_pct = float((lh["market_value"] / total_asset).max() * 100)
        cash_pct = (live_cash / total_asset * 100) if total_asset > 0 else 0.0

        lines += [
            "",
            "### 资金管理快照（实盘股票池）",
            f"- 当前持仓: {holdings_count} / {cap.max_holdings} 只，现金占比 {_fmt_pct(cash_pct, 1)}",
            f"- 最大单股占比: {_fmt_pct(max_single_pct, 1)}（策略上限 {cap.max_single_pct * 100:.0f}%）",
            f"- 市场环境仓位系数: strong={ENV_POSITION_FACTORS.get('strong', 1.0)*100:.0f}% / neutral={ENV_POSITION_FACTORS.get('neutral', 0.7)*100:.0f}% / weak={ENV_POSITION_FACTORS.get('weak', 0.0)*100:.0f}%",
        ]

        if max_single_pct > cap.max_single_pct * 100 + 1e-9:
            verdict = "⚠️ 当前实盘快照的单股集中度明显高于策略上限，资金管理仍需收敛"
        elif analysis_df.empty:
            verdict = "⚠️ 缺少历史买入样本，止盈止损只能看当前参数与仓位快照"
        else:
            verdict = "✅ 止盈止损规则已形成可量化触发统计，资金管理框架可继续跟踪"
        lines.append(f"\n**结论**: {verdict}")
    except Exception as e:
        import traceback
        lines += ["", "## 3. 止盈止损 + 资金管理", f"- ❌ 分析失败: {e}", ""]

    lines += [
        "",
        "---",
        "*本报告由回望 skill 自动生成，每周日 22:00 更新*",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    result = run()
    current_params = _load_current_stop_params()
    best_params = _parse_best_params(result)
    if best_params:
        best_params["current_params_payload"] = current_params
        best_params["should_update"] = _check_param_improvement(current_params, best_params, best_params)
        _update_strategy_params(best_params)
    result = _append_param_suggestion_section(result, best_params, current_params)
    report_path = _write_report(result)
    print(result)
    print(f"\nReport saved to: {report_path}")

    _print_hermes_summary(result, report_path)
