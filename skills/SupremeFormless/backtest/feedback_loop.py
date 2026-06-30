# -*- coding: utf-8 -*-
"""闭环进化：评分→回望→反馈→优化。

统一收口各评分、调池规则与形态选股的只读回望验证。
本模块只生成验证结果和优化建议，不直接修改评分参数或实盘策略参数。

支持 8:1:1 滚动窗口样本隔离（P0#3）。
"""

from __future__ import annotations

import importlib
import traceback
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

MODULE_VALIDATORS: dict[str, tuple[str, str, str]] = {
    "scoring_four": (
        "三维评分",
        "skills.SupremeFormless.scoring.three_dimension.batch_scoring",
        "validate_with_backtest",
    ),
    "scoring_trending": (
        "趋势评分",
        "skills.SupremeFormless.scoring.trending.trending_score",
        "validate_with_backtest",
    ),
    "scoring_pnl": (
        "盈亏评分",
        "skills.SupremeFormless.scoring.pnl.pnl_score",
        "validate_with_backtest",
    ),
    "scoring_pnl_v2": (
        "盈亏评分V2（交易盈亏为核心）",
        "skills.SupremeFormless.scoring.pnl.pnl_v2.scorer",
        "validate_with_backtest",
    ),
    "pool_rules": (
        "调池规则",
        "skills.SupremeFormless.scoring.pool_rules",
        "validate_pool_thresholds",
    ),
    "pattern": (
        "形态选股",
        "skills.SupremeFormless.stock_pool.pattern_selector",
        "validate_pattern_pnl",
    ),
}


# ═══════════════════════════════════════════════════════════════════════
# 样本隔离 — 8:1:1 滚动窗口（P0#3）
# ═══════════════════════════════════════════════════════════════════════


def _compute_rolling_window(
    as_of: date | None = None,
    window_months: int = 12,
) -> dict[str, Any]:
    """计算 8:1:1 滚动窗口的日期边界。

    取最近 window_months 个月的交易日，按 8:1:1 划分为
    训练集 / 验证集 / 测试集。

    Args:
        as_of: 基准日期（默认今天）。
        window_months: 回溯月数（默认 12）。

    Returns:
        {
            "as_of": "2026-06-30",          # 基准日期
            "window_months": 12,             # 窗口月数
            "train": {"start": "...", "end": "..."},     # 训练集
            "validate": {"start": "...", "end": "..."},  # 验证集
            "test": {"start": "...", "end": "..."},      # 测试集
            "total_days": 252,               # 总交易日数
            "split_ratio": "8:1:1",
        }
    """
    if as_of is None:
        as_of = date.today()

    # 尝试从数据库获取实际交易日，失败时用日历天数估算
    all_trade_dates: list[str] = []
    try:
        import psycopg
        from psycopg.rows import dict_row

        conn_str = (
            "postgresql://postgres@127.0.0.1:5432/supremeformless"
        )
        with psycopg.connect(conn_str, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT trade_date
                    FROM public.stock_daily
                    WHERE trade_date IS NOT NULL
                      AND trade_date >= %s::date - (%s || ' months')::interval
                      AND trade_date <= %s::date
                    ORDER BY trade_date ASC
                    """,
                    (as_of.isoformat(), window_months, as_of.isoformat()),
                )
                rows = cur.fetchall()
                all_trade_dates = [
                    str(row["trade_date"])[:10] for row in rows
                ]
    except Exception:
        pass

    # 数据库查询失败时，用日历天估算（仅做 fallback）
    if not all_trade_dates:
        start_date = as_of - timedelta(days=window_months * 30)
        current = start_date
        while current <= as_of:
            if current.weekday() < 5:  # 周一到周五
                all_trade_dates.append(current.isoformat())
            current += timedelta(days=1)

    if not all_trade_dates:
        return {
            "as_of": as_of.isoformat(),
            "window_months": window_months,
            "error": "无法获取交易日数据",
            "train": {"start": None, "end": None},
            "validate": {"start": None, "end": None},
            "test": {"start": None, "end": None},
            "total_days": 0,
            "split_ratio": "8:1:1",
        }

    total_days = len(all_trade_dates)
    train_end = int(total_days * 0.8)
    validate_end = int(total_days * 0.9)

    # 保证至少各有 1 个交易日
    train_end = max(train_end, 1)
    validate_end = max(validate_end, train_end + 1)
    validate_end = min(validate_end, total_days - 1)

    train_dates = all_trade_dates[:train_end]
    validate_dates = all_trade_dates[train_end:validate_end]
    test_dates = all_trade_dates[validate_end:]

    return {
        "as_of": as_of.isoformat(),
        "window_months": window_months,
        "train": {
            "start": train_dates[0] if train_dates else None,
            "end": train_dates[-1] if train_dates else None,
            "count": len(train_dates),
        },
        "validate": {
            "start": validate_dates[0] if validate_dates else None,
            "end": validate_dates[-1] if validate_dates else None,
            "count": len(validate_dates),
        },
        "test": {
            "start": test_dates[0] if test_dates else None,
            "end": test_dates[-1] if test_dates else None,
            "count": len(test_dates),
        },
        "total_days": total_days,
        "split_ratio": "8:1:1",
    }


# ═══════════════════════════════════════════════════════════════════════
# Auto-evolution 的 comparator — 在验证集窗口上做比较（P0#3.4）
# ═══════════════════════════════════════════════════════════════════════


def _comparator_on_validate_window(
    new_metric: float,
    old_metric: float,
    metric_name: str = "ic",
    *,
    higher_is_better: bool = True,
    window_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """在验证集窗口上比较新旧指标，测试集仅用于最终报告。

    Args:
        new_metric: 新参数下的指标值（在验证集上计算）。
        old_metric: 旧参数下的指标值（在验证集上计算）。
        metric_name: 指标名称（如 "ic", "win_rate", "avg_return"）。
        higher_is_better: 指标是否越高越好。
        window_info: 窗口信息（来自 _compute_rolling_window）。

    Returns:
        {
            "improved": bool,
            "delta": float,
            "metric_name": str,
            "new_value": float,
            "old_value": float,
            "window": {...},  # 附加窗口信息
        }
    """
    delta = new_metric - old_metric
    if higher_is_better:
        improved = delta > 0
    else:
        improved = delta < 0

    result: dict[str, Any] = {
        "improved": improved,
        "delta": round(delta, 6),
        "metric_name": metric_name,
        "new_value": round(new_metric, 6),
        "old_value": round(old_metric, 6),
    }
    if window_info:
        result["window"] = {
            "validate_start": window_info.get("validate", {}).get("start"),
            "validate_end": window_info.get("validate", {}).get("end"),
            "validate_count": window_info.get("validate", {}).get("count"),
            "split_ratio": window_info.get("split_ratio", "8:1:1"),
        }
    return result


def _load_validator(module_key: str) -> Callable[[], dict[str, Any]]:
    """按模块 key 懒加载验证函数，避免入口 import 阶段连接数据库。"""
    if module_key not in MODULE_VALIDATORS:
        supported = ", ".join(sorted(MODULE_VALIDATORS))
        raise ValueError(f"未知回望模块: {module_key}，支持: {supported}")
    _label, module_path, func_name = MODULE_VALIDATORS[module_key]
    module = importlib.import_module(module_path)
    func = getattr(module, func_name)
    return func


def run_module_feedback(module_key: str) -> dict[str, Any]:
    """运行单个模块的只读回望验证，异常会结构化返回便于总报告展示。"""
    label = MODULE_VALIDATORS.get(module_key, (module_key, "", ""))[0]
    started_at = datetime.now().isoformat(timespec="seconds")
    try:
        validator = _load_validator(module_key)
        result = validator()
        return {
            "module": module_key,
            "label": label,
            "status": "ok",
            "started_at": started_at,
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "result": result,
        }
    except Exception as exc:  # pragma: no cover - 运行期数据库/依赖异常需报告而不是吞掉
        return {
            "module": module_key,
            "label": label,
            "status": "error",
            "started_at": started_at,
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "error": str(exc),
            "traceback": traceback.format_exc(limit=5),
        }


def run_full_feedback(
    modules: list[str] | None = None,
    split_mode: bool = False,
    window_months: int = 12,
) -> dict[str, Any]:
    """全量回望验证，返回所有模块的验证结果。

    支持 8:1:1 滚动窗口样本隔离（P0#3）。

    Args:
        modules: 指定验证模块列表，None 则验证全部。
        split_mode: 是否启用 8:1:1 滚动窗口隔离。
        window_months: split_mode 有效，回溯月数（默认 12）。

    Returns:
        {
            "generated_at": "...",
            "status": "ok" | "partial",
            "module_count": int,
            "ok_count": int,
            "results": {...},
            "window": {...},  # split_mode=True 时附加
        }
    """
    targets = modules or list(MODULE_VALIDATORS)
    window_info: dict[str, Any] | None = None
    if split_mode:
        window_info = _compute_rolling_window(window_months=window_months)

    # 将窗口信息传给每个 validator 的调用环境（通过全局变量或 kwargs）
    # 各 validator 自行在函数内通过 _compute_rolling_window() 获取窗口
    results = {module_key: run_module_feedback(module_key) for module_key in targets}
    ok_count = sum(1 for payload in results.values() if payload.get("status") == "ok")
    payload: dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "status": "ok" if ok_count == len(targets) else "partial",
        "module_count": len(targets),
        "ok_count": ok_count,
        "results": results,
    }
    if window_info:
        payload["window"] = window_info
    return payload


def _fmt_pct(value: Any, digits: int = 1) -> str:
    """将 0-1 或百分数兼容格式化。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    if abs(number) <= 1:
        number *= 100
    return f"{number:.{digits}f}%"


def _fmt_num(value: Any, digits: int = 4) -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "-"


def _extract_suggestions(payload: dict[str, Any]) -> list[str]:
    """从不同验证结果结构中提取优化建议。"""
    result = payload.get("result") or {}
    suggestions = result.get("suggestions") or result.get("optimization_suggestions") or []
    if isinstance(suggestions, str):
        return [suggestions]
    return [str(item) for item in suggestions]


def get_optimization_report(results: dict[str, Any]) -> str:
    """基于验证结果，生成 Markdown 格式的优化建议报告。"""
    result_map = results.get("results", results)
    lines = [
        "# 回望闭环优化建议报告",
        "",
        f"- 生成时间：{results.get('generated_at', datetime.now().isoformat(timespec='seconds'))}",
        f"- 模块数量：{results.get('module_count', len(result_map))}",
        f"- 成功模块：{results.get('ok_count', sum(1 for item in result_map.values() if item.get('status') == 'ok'))}",
        "",
        "## 模块概览",
        "",
        "| 模块 | 状态 | 核心指标 |",
        "|---|---|---|",
    ]

    for module_key, payload in result_map.items():
        label = payload.get("label") or MODULE_VALIDATORS.get(module_key, (module_key, "", ""))[0]
        status = payload.get("status", "unknown")
        result = payload.get("result") or {}
        metrics: list[str] = []
        if "ic" in result:
            ic = result.get("ic") or {}
            metrics.append(f"IC={_fmt_num(ic.get('ic'))}, 样本={ic.get('sample_count', '-')}")
        if "best_params" in result:
            metrics.append(f"最优参数={result.get('best_params')}")
        if "best_threshold" in result:
            metrics.append(f"最优阈值={result.get('best_threshold')}")
        if "win_rate" in result:
            metrics.append(f"胜率={_fmt_pct(result.get('win_rate'))}")
        if "sample_count" in result and not metrics:
            metrics.append(f"样本={result.get('sample_count')}")
        if status != "ok":
            metrics.append(str(payload.get("error", "执行失败")))
        lines.append(f"| {label} | {status} | {'；'.join(metrics) if metrics else '-'} |")

    lines.extend(["", "## 优化建议", ""])
    any_suggestion = False
    for module_key, payload in result_map.items():
        label = payload.get("label") or MODULE_VALIDATORS.get(module_key, (module_key, "", ""))[0]
        suggestions = _extract_suggestions(payload)
        if not suggestions:
            continue
        any_suggestion = True
        lines.append(f"### {label}")
        for item in suggestions:
            lines.append(f"- {item}")
        lines.append("")
    if not any_suggestion:
        lines.append("- 暂无明确调参建议；建议先补齐历史样本后继续观察。")

    lines.extend(
        [
            "",
            "## 执行边界",
            "",
            "- 本报告只读验证，不自动修改评分阈值、仓位比例或实盘策略参数。",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# 新功能：PnL 校准闭环、评分优化建议、调参建议落地
# ---------------------------------------------------------------------------


def run_pnl_calibration(conn=None, dry_run=False):
    """执行 PnL 校准回填闭环。

    从 calibration_feedback 模块调用主入口，回填 stock_pnl_score_calibration
    表的 actual_pnl_pct。

    Args:
        conn: 数据库连接（psycopg2），None 时自动从 pnl_factor.get_conn 获取。
        dry_run: 为 True 时不写入数据库，仅返回待处理记录统计。

    Returns:
        {"status": "ok", "calibration": {...}} 或 {"status": "error", "error": "..."}
    """
    try:
        from skills.SupremeFormless.scoring.pnl.calibration_feedback import (
            run_calibration_feedback,
        )
        from skills.SupremeFormless.scoring.pnl.pnl_factor import get_conn, put_conn

        should_close = conn is None
        if should_close:
            conn = get_conn()

        try:
            stats = run_calibration_feedback(conn, dry_run=dry_run)
        finally:
            if should_close:
                put_conn(conn)

        return {"status": "ok", "calibration": stats}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def run_scoring_feedback(modules=None, split_mode: bool = False, window_months: int = 12):
    """执行评分 IC/分档验证 + 优化建议闭环。

    先调用现有 run_full_feedback 跑各模块验证结果，
    再对三个核心评分模块（scoring_four、scoring_trending、scoring_pnl）
    调用 get_score_optimization_suggestions 获取详尽调参建议。

    支持 8:1:1 滚动窗口样本隔离（P0#3）。

    Args:
        modules: 指定验证模块列表，None 则验证全部。
        split_mode: 是否启用 8:1:1 滚动窗口隔离。
        window_months: split_mode 有效，回溯月数（默认 12）。

    Returns:
        {"status": "ok", "full_feedback": {...}, "suggestions": {...}}
        或 {"status": "error", "error": "..."}
    """
    try:
        from skills.SupremeFormless.scoring.backtest_feedback import (
            get_score_optimization_suggestions,
        )

        # 第一步：跑各模块验证结果（传递 split_mode / window_months）
        full_feedback = run_full_feedback(modules, split_mode=split_mode, window_months=window_months)

        # 第二步：对评分模块生成调优建议
        SCORING_MODULE_CONFIGS = {
            "scoring_four": {"table": "public.stock_score", "col": "total_score", "days": 20},
            "scoring_trending": {"table": "public.stock_score", "col": "trending_score", "days": 10},
            "scoring_pnl": {"table": "public.stock_pnl_score_daily", "col": "score", "days": 20},
        }

        suggestions = {}
        for module_key, cfg in SCORING_MODULE_CONFIGS.items():
            try:
                sug = get_score_optimization_suggestions(
                    score_table=cfg["table"],
                    score_col=cfg["col"],
                    days=cfg["days"],
                )
                suggestions[module_key] = sug
            except Exception as exc:
                suggestions[module_key] = [f"生成调参建议失败: {exc}"]

        return {
            "status": "ok",
            "full_feedback": full_feedback,
            "suggestions": suggestions,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


def apply_suggestions(results, conn=None):
    """将评分调参建议写入 hindsight.hindsight_validation 表。

    不再返回 blocked 占位；真实写入数据库。
    支持 window 元数据写入（P0#3 样本隔离）。

    Args:
        results: run_scoring_feedback 的返回值。
        conn: 数据库连接（psycopg2），None 时自动获取。

    Returns:
        {"status": "ok", "written": int, "window_written": bool}
        或 {"status": "error", "error": "..."}
    """
    try:
        from skills.SupremeFormless.scoring.config import get_window_version
        from skills.SupremeFormless.scoring.pnl.pnl_factor import get_conn, put_conn

        should_close = conn is None
        if should_close:
            conn = get_conn()

        try:
            suggestions = (results or {}).get("suggestions") or {}
            written = 0
            window_written = False

            # ── 写入 window 元数据 ──
            full_feedback = (results or {}).get("full_feedback") or {}
            window_info = full_feedback.get("window")
            if window_info:
                window_version = get_window_version()
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO hindsight.hindsight_validation
                            (hindsight_id, validation_type, result_status, metrics)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (hindsight_id) DO UPDATE
                            SET metrics = EXCLUDED.metrics,
                                updated_at = NOW()
                        """,
                        (
                            "rolling_window_metadata",
                            "window_metadata",
                            "ok",
                            {
                                "window": window_info,
                                "window_version": window_version,
                                "source": "feedback_loop",
                            },
                        ),
                    )
                    window_written = True
                    written += 1

            with conn.cursor() as cur:
                for module_key, sug_list in suggestions.items():
                    hindsight_id = f"score_suggestion_{module_key}"
                    metrics = {
                        "suggestions": [str(item) for item in sug_list],
                        "source": "feedback_loop",
                    }
                    # 附加 window 信息到每条建议
                    if window_info:
                        from skills.SupremeFormless.scoring.config import (
                            get_window_version,
                        )

                        metrics["window"] = {
                            "window_version": get_window_version(),
                            "split_ratio": window_info.get("split_ratio", "8:1:1"),
                            "validate_end": window_info.get("validate", {}).get("end"),
                            "test_end": window_info.get("test", {}).get("end"),
                        }
                    cur.execute(
                        """
                        INSERT INTO hindsight.hindsight_validation
                            (hindsight_id, validation_type, result_status, metrics)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (hindsight_id, "score_suggestion", "suggestion", metrics),
                    )
                    written += 1
            conn.commit()
        finally:
            if should_close:
                put_conn(conn)

        return {"status": "ok", "written": written, "window_written": window_written}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
