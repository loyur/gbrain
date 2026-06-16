# -*- coding: utf-8 -*-
"""闭环进化：评分→回望→反馈→优化。

统一收口各评分、QMT 策略、调池规则与形态选股的只读回望验证。
本模块只生成验证结果和优化建议，不直接修改评分参数或实盘策略参数。
"""

from __future__ import annotations

import importlib
import traceback
from collections.abc import Callable
from datetime import datetime
from typing import Any

MODULE_VALIDATORS: dict[str, tuple[str, str, str]] = {
    "qmt_buy": (
        "QMT 买入策略",
        "skills.SupremeFormless.qmt.strategies.buy_strategy",
        "validate_buy_signals",
    ),
    "qmt_stop": (
        "QMT 止盈止损策略",
        "skills.SupremeFormless.qmt.strategies.stop_loss_profit",
        "sweep_stop_loss_params",
    ),
    "qmt_capital": (
        "QMT 资金管理策略",
        "skills.SupremeFormless.qmt.strategies.capital_management",
        "validate_position_sizing",
    ),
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


def run_full_feedback(modules: list[str] | None = None) -> dict[str, Any]:
    """全量回望验证，返回所有模块的验证结果。"""
    targets = modules or list(MODULE_VALIDATORS)
    results = {module_key: run_module_feedback(module_key) for module_key in targets}
    ok_count = sum(1 for payload in results.values() if payload.get("status") == "ok")
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "status": "ok" if ok_count == len(targets) else "partial",
        "module_count": len(targets),
        "ok_count": ok_count,
        "results": results,
    }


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
            "- `apply_suggestions()` 为占位接口，应用任何参数建议前需主公确认。",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def apply_suggestions(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
    """应用优化建议占位；参数修改属于敏感动作，必须先确认。"""
    return {
        "status": "blocked",
        "reason": "回望建议只生成报告，不自动应用；修改评分/策略参数需主公确认。",
    }
