# -*- coding: utf-8 -*-
"""影子账户回测复刻：将规则映射为回测策略并计算归因。"""

from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.backtest.core import BacktestDataFetcher, BacktestEngine, BacktestStrategy
from skills.SupremeFormless.core.settings import get_db_url

from .roundtrip import build_roundtrips
from .shadow import analyze_shadow
from .shadow_models import AttributionBreakdown, ShadowBacktestResult, ShadowProfile, ShadowRule

logger = logging.getLogger(__name__)


class _ShadowStrategy(BacktestStrategy):
    """基于影子规则的轻量策略。"""

    def __init__(self, rules: list[ShadowRule], universe: list[str], date_end: str | None = None) -> None:
        self.rules = list(rules)
        self.universe = [str(item).upper() for item in universe]
        self._position_rule: dict[str, dict[str, Any]] = {}
        self._today_scores: dict[str, float] = {}
        self._date_end = date_end

    def get_name(self) -> str:
        return "ShadowProfileReplay"

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        prices = state.get("prices", {}) or {}
        positions = state.get("positions", {}) or {}
        cash = float(state.get("cash", 0.0))
        hold_signals: list[dict[str, Any]] = []

        # 先处理平仓：按持仓天数达到上限
        for symbol, pos in list(positions.items()):
            assigned = self._position_rule.get(symbol)
            if not assigned:
                continue
            rule_id = assigned["rule_id"]
            exit_days = assigned["exit_days"]
            entry_date = str(pos.get("entry_date", trade_date))
            hold_days = _calc_days(entry_date, trade_date)
            if hold_days >= exit_days:
                hold_signals.append(
                    {
                        "action": "sell",
                        "symbol": symbol,
                        "reason": f"{rule_id} 达到最大持仓时长 {exit_days}d",
                    }
                )
                self._position_rule.pop(symbol, None)

        # 新开仓：最多挑 2 个最强命中候选
        if not self.universe:
            return hold_signals
        cash_per_signal = max(20000.0, cash * 0.15) if cash > 0 else 0.0
        candidates = []
        for symbol in self.universe:
            if symbol in positions:
                continue
            snap = prices.get(symbol, {})
            current_price = _safe_float(snap.get("close"), 0.0)
            if current_price <= 0:
                continue
            matched = self._match_today(symbol, snap, trade_date)
            if matched is None:
                continue
            score, matched_rule = matched
            candidates.append((score, symbol, matched_rule))

        for _, symbol, matched_rule in sorted(candidates, reverse=True)[:2]:
            hold_signals.append(
                {
                    "action": "buy",
                    "symbol": symbol,
                    "target_value": cash_per_signal,
                    "reason": f"{matched_rule.rule_id} 命中，期望持有 {matched_rule.holding_days_range}",
                }
            )
            self._position_rule[symbol] = {
                "rule_id": matched_rule.rule_id,
                "exit_days": max(int(matched_rule.holding_days_range[1]), 1),
            }
        return hold_signals

    def _match_today(
        self,
        symbol: str,
        snapshot: dict[str, Any],
        trade_date: str,
    ) -> tuple[float, ShadowRule] | None:
        close = _safe_float(snapshot.get("close"), 0.0)
        if close <= 0:
            return None

        best_score = 0.0
        best_rule: ShadowRule | None = None
        weekday = _safe_weekday(trade_date)
        for rule in self.rules:
            score = float(rule.weight)
            entry = rule.entry_condition
            if entry.get("entry_hour"):
                score *= 0.95
            if entry.get("entry_weekday"):
                w = _condition_to_range(entry.get("entry_weekday"))
                if w is not None:
                    lo, hi = w
                    if not (lo <= weekday <= hi):
                        continue
                else:
                    continue
            best_score = max(best_score, score)
            best_rule = rule
        if best_rule is None:
            return None
        return best_score, best_rule


def run_shadow_backtest(
    profile: ShadowProfile,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    symbols: list[str] | None = None,
    initial_capital: float = 100_000.0,
) -> ShadowBacktestResult:
    """基于影子规则回测并输出归因。"""
    if profile is None:
        raise ValueError("profile is required")

    resolved_symbols = [str(s).strip().upper() for s in (symbols or []) if s]
    if not resolved_symbols:
        resolved_symbols = _fetch_default_symbols(profile)
    if not resolved_symbols:
        raise ValueError("no symbols available for shadow backtest")

    start, end = _resolve_dates(start_date, end_date, resolved_symbols)
    if not start or not end:
        raise ValueError("invalid backtest date range")

    price_data = _load_price_data(resolved_symbols, start, end)
    if not price_data:
        logger.warning("未命中股池回测行情，回退空白行情样本")
    data_fetcher = BacktestDataFetcher(price_data=price_data, trading_dates=_trading_dates_from_price_data(price_data))

    strategy = _ShadowStrategy(profile.rules, resolved_symbols, date_end=end)
    engine = BacktestEngine(
        strategy=strategy,
        data_fetcher=data_fetcher,
        initial_capital=initial_capital,
        lot_size=100,
    )
    result = engine.run(start_date=start, end_date=end, persist_run_card=False)

    attribution, shadow_total, real_total = _calc_attribution(profile, result, resolved_symbols)
    metrics = dict(result.metrics)
    metrics["shadow_total_pnl"] = round(shadow_total, 4)
    metrics["real_total_pnl"] = round(real_total, 4)
    metrics["trade_date_range"] = f"{start}~{end}"

    equity_curves = {
        "portfolio": [
            (item.get("trade_date"), float(item.get("net_value", 0.0)))
            for item in result.to_dict().get("net_value_curve", [])
        ]
    }

    return ShadowBacktestResult(
        metrics={k: float(v) for k, v in metrics.items() if _is_numeric(v)},
        equity_curves=equity_curves,
        attribution=attribution,
        delta_pnl=round(shadow_total - real_total, 4),
    )


def _resolve_dates(
    start_date: str | None,
    end_date: str | None,
    symbols: list[str],
) -> tuple[str | None, str | None]:
    if start_date and end_date:
        return start_date, end_date
    dates = _load_symbol_dates(symbols)
    if not dates:
        return None, None
    sorted_dates = sorted(dates)
    start = start_date or sorted_dates[0]
    end = end_date or sorted_dates[-1]
    return start, end


def _load_default_profile() -> ShadowProfile | None:
    payload = analyze_shadow()
    profile_dict = payload.get("shadow_profile")
    if not profile_dict:
        return None
    rules = []
    for item in profile_dict.get("rules", []):
        rules.append(
            ShadowRule(
                rule_id=item["rule_id"],
                human_text=item["human_text"],
                entry_condition=dict(item["entry_condition"]),
                exit_condition=dict(item["exit_condition"]),
                holding_days_range=tuple(item["holding_days_range"]),
                support_count=int(item["support_count"]),
                coverage_rate=float(item["coverage_rate"]),
                weight=float(item.get("weight", 1.0)),
            )
        )
    return ShadowProfile(
        shadow_id=profile_dict["shadow_id"],
        created_at=profile_dict["created_at"],
        profitable_roundtrips=int(profile_dict["profitable_roundtrips"]),
        total_roundtrips=int(profile_dict["total_roundtrips"]),
        date_range=tuple(profile_dict["date_range"]),
        rules=tuple(rules),
        preferred_markets=tuple(profile_dict["preferred_markets"]),
        typical_holding_days=tuple(profile_dict["typical_holding_days"]),
    )


def _fetch_default_symbols(profile: ShadowProfile) -> list[str]:
    # 使用推荐池 + 候选池（当可用）作为回测宇宙，避免空白运行
    symbols = set()
    try:
        with _connect_db() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                for table in ("pool_recommend", "pool_candidate"):
                    try:
                        cur.execute(
                            f"SELECT ts_code FROM {table} WHERE COALESCE(active, true) = true"
                        )
                    except Exception:
                        continue
                    for row in cur.fetchall():
                        code = _normalize_code(row.get("ts_code", ""))
                        if code:
                            symbols.add(code)
    except Exception:
        pass

    if symbols:
        return sorted(symbols)

    # 回退：使用持仓中出现过的标的
    try:
        with _connect_db() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SELECT DISTINCT ts_code FROM portfolio_holding WHERE status = 'closed'")
                for row in cur.fetchall():
                    code = _normalize_code(row.get("ts_code", ""))
                    if code:
                        symbols.add(code)
    except Exception:
        pass
    return sorted(symbols)


def _load_price_data(symbols: list[str], start_date: str, end_date: str) -> dict[str, dict[str, dict[str, float]]]:
    if not symbols:
        return {}
    out: dict[str, dict[str, dict[str, float]]] = {}
    with _connect_db() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT ts_code, trade_date, open, close, high, low, vol
                FROM public.stock_daily
                WHERE ts_code = ANY(%s)
                  AND trade_date >= %s::date
                  AND trade_date <= %s::date
                ORDER BY ts_code, trade_date
                """,
                (symbols, _normalize_trade_date(start_date), _normalize_trade_date(end_date)),
            )
            for row in cur.fetchall():
                code = _normalize_code(row.get("ts_code", ""))
                if not code:
                    continue
                out.setdefault(code, {})
                dt = str(row.get("trade_date")).replace("-", "")
                row_date = _normalize_trade_date(str(row.get("trade_date")))
                if not row_date:
                    continue
                out[code][row_date] = {
                    "open": _safe_float(row.get("open"), 0.0),
                    "close": _safe_float(row.get("close"), _safe_float(row.get("open"), 0.0)),
                    "high": _safe_float(row.get("high"), _safe_float(row.get("open"), 0.0)),
                    "low": _safe_float(row.get("low"), _safe_float(row.get("open"), 0.0)),
                    "volume": _safe_float(row.get("vol"), 0.0),
                }
    return out


def _load_symbol_dates(symbols: list[str]) -> list[str]:
    dates: set[str] = set()
    with _connect_db() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT DISTINCT REPLACE(trade_date::text, '-', '') AS trade_date
                FROM public.stock_daily
                WHERE ts_code = ANY(%s)
                ORDER BY trade_date
                """,
                (symbols,),
            )
            for row in cur.fetchall():
                date_value = row.get("trade_date")
                text = str(date_value or "").strip()
                if text:
                    dates.add(text)
    return sorted(dates)


def _trading_dates_from_price_data(price_data: dict[str, dict[str, dict[str, float]]]) -> list[str]:
    dates = set()
    for series in price_data.values():
        dates.update(series.keys())
    return sorted(dates)


def _calc_attribution(
    profile: ShadowProfile,
    bt_result: Any,
    symbols: list[str],
) -> tuple[AttributionBreakdown, float, float]:
    bt_dict = bt_result.to_dict() if hasattr(bt_result, "to_dict") else {}
    shadow_total = sum(
        _safe_float(item.get("pnl"), 0.0)
        for item in bt_dict.get("trade_records", [])
        if item.get("action") == "sell"
    )

    # 真实回合用于对照归因
    real_roundtrips = build_roundtrips(10000)
    real_roundtrips = [rt for rt in real_roundtrips if _normalize_code(rt.get("ts_code", "")) in set(symbols)]
    market_cap_buckets = _load_market_cap_buckets(
        [_normalize_code(rt.get("ts_code", "")) for rt in real_roundtrips]
    )
    real_total = sum(_safe_float(rt.get("pnl"), 0.0) for rt in real_roundtrips)
    if real_total == 0 and shadow_total == 0:
        return AttributionBreakdown(0.0, 0.0, 0.0, 0.0, 0.0), 0.0, 0.0

    rules = profile.rules
    noise = 0.0
    early = 0.0
    late = 0.0

    for rt in real_roundtrips:
        matched_rule = _find_matching_rule(rt, rules, market_cap_buckets)
        if matched_rule is None:
            noise -= _safe_float(rt.get("pnl"), 0.0)
            continue
        hold_days = int(_safe_float(rt.get("hold_days"), 0.0))
        rule_lo, rule_hi = matched_rule.holding_days_range
        if hold_days < rule_lo and rule_lo > 0:
            early -= _safe_float(rt.get("pnl"), 0.0) * (rule_lo - hold_days) / max(rule_lo, 1)
        if hold_days > rule_hi and rule_hi > 0:
            late -= _safe_float(rt.get("pnl"), 0.0) * (hold_days - rule_hi) / max(rule_hi, 1)

    expected_count = _estimate_expected_trades(profile, start_at=_min_exit_date(real_roundtrips), end_at=_max_exit_date(real_roundtrips))
    real_count = len(real_roundtrips)
    over_trades = max(0, real_count - expected_count)
    avg_abs_pnl = (
        sum(abs(_safe_float(rt.get("pnl"), 0.0)) for rt in real_roundtrips) / max(real_count, 1)
    )
    over = -float(over_trades) * avg_abs_pnl * 0.1

    missed = round(shadow_total - real_total - noise - early - late - over, 4)
    return (
        AttributionBreakdown(
            missed_signals_pnl=missed,
            noise_trades_pnl=round(noise, 4),
            early_exit_pnl=round(early, 4),
            late_exit_pnl=round(late, 4),
            overtrading_pnl=round(over, 4),
        ),
        float(shadow_total),
        float(real_total),
    )


def _find_matching_rule(
    rt: dict[str, Any],
    rules: tuple[ShadowRule, ...],
    market_cap_buckets: dict[str, str] | None = None,
) -> ShadowRule | None:
    hold_days = _safe_float(rt.get("hold_days"), 0.0)
    pnl_pct = _safe_float(rt.get("pnl_pct"), 0.0)
    weekday = _safe_weekday(_safe_string(rt.get("entry_date")))
    hour = _parse_hour(_safe_string(rt.get("entry_date")))
    direction = 1 if str(rt.get("direction", "long")).lower().startswith("long") else -1
    market = _guess_market(_safe_string(rt.get("ts_code")))
    bucket = _get_bucket_for_code(market_cap_buckets or {}, _safe_string(rt.get("ts_code")))

    for rule in rules:
        entry = rule.entry_condition
        if entry.get("entry_hour"):
            lo, hi = _condition_to_range(entry.get("entry_hour"), default=(0, 23))
            if not (lo <= hour <= hi):
                continue
        if entry.get("entry_weekday"):
            lo, hi = _condition_to_range(entry.get("entry_weekday"), default=(0, 4))
            if not (lo <= weekday <= hi):
                continue
        if entry.get("market") and str(entry.get("market")) != str(market):
            continue
        hold_lo, hold_hi = rule.holding_days_range
        if hold_days < hold_lo or hold_days > hold_hi:
            continue
        direction_cond = entry.get("direction")
        if direction_cond not in (None, "", direction):
            continue
        if entry.get("market_cap_bucket") and str(entry.get("market_cap_bucket")) != str(bucket):
            continue
        if rule.exit_condition.get("pnl_pct") and not _condition_match(
            pnl_pct,
            rule.exit_condition.get("pnl_pct"),
        ):
            continue
        return rule
    return None


def _estimate_expected_trades(profile: ShadowProfile, start_at: str | None, end_at: str | None) -> int:
    if not start_at or not end_at:
        return len(profile.rules)
    start = _to_datetime(start_at)
    end = _to_datetime(end_at)
    if start is None or end is None:
        return len(profile.rules)
    days = max((end - start).days, 1)
    hold = max(profile.typical_holding_days[0], 1.0)
    base = max(int(days / hold), len(profile.rules))
    return max(1, base)


def _min_exit_date(roundtrips: list[dict[str, Any]]) -> str | None:
    dates = [_safe_string(rt.get("exit_date")) for rt in roundtrips if rt.get("exit_date")]
    return min(dates) if dates else None


def _max_exit_date(roundtrips: list[dict[str, Any]]) -> str | None:
    dates = [_safe_string(rt.get("exit_date")) for rt in roundtrips if rt.get("exit_date")]
    return max(dates) if dates else None


def _load_market_cap_buckets(codes: list[str]) -> dict[str, str]:
    unique = sorted({_normalize_code(code) for code in codes if code})
    if not unique:
        return {}
    out: dict[str, str] = {}
    try:
        with _connect_db() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT ts_code
                    FROM stock_basic
                    WHERE ts_code = ANY(%s)
                    """,
                    (unique,),
                )
                for row in cur.fetchall():
                    code = _normalize_code(row.get("ts_code", ""))
                    if code:
                        out[code] = _bucket_market_cap(None)
    except Exception:
        pass
    return out


def _get_bucket_for_code(buckets: dict[str, str], code: str) -> str:
    return buckets.get(_normalize_code(code), "中盘")


def _connect_db():
    return psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=8)


def _normalize_code(code: str) -> str:
    text = str(code or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        return text
    if len(text) == 6 and text.isdigit():
        market = "SH" if text.startswith("6") else "BJ" if text.startswith(("4", "8")) else "SZ"
        return f"{text}.{market}"
    return text


def _normalize_trade_date(value: str) -> str:
    text = str(value or "").strip().replace("-", "")
    return text[:8]


def _guess_market(code: str) -> str:
    text = str(code).strip()
    if text.startswith("6"):
        return "SH"
    if text.startswith(("0", "3", "2")):
        return "SZ"
    return "BJ"


def _bucket_market_cap(_: float | None) -> str:
    if _ is None:
        return "中盘"
    if _ < 5e9:
        return "超小盘"
    if _ < 2e10:
        return "小盘"
    if _ < 1e11:
        return "中盘"
    if _ < 5e11:
        return "大盘"
    return "超大盘"

def _safe_float(value: object, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_string(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _safe_weekday(trade_date: str) -> int:
    dt = _to_datetime(trade_date)
    if dt is None:
        return 0
    return dt.weekday()


def _parse_hour(entry: str) -> int:
    dt = _to_datetime(entry)
    if dt is None:
        return 9
    return int(dt.hour or 9)


def _to_datetime(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt)
        except Exception:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None


def _calc_days(start: str, end: str) -> int:
    left = _to_datetime(start)
    right = _to_datetime(end)
    if left is None or right is None:
        return 0
    return max((right - left).days, 0)


def _condition_to_range(condition: Any, default: tuple[int, int] = (0, 23)) -> tuple[int, int]:
    if isinstance(condition, dict):
        lo = int(_safe_float(condition.get("min"), default[0]))
        hi = int(_safe_float(condition.get("max"), default[1]))
        return lo, hi
    return default


def _condition_match(value: float, condition: Any) -> bool:
    if not isinstance(condition, dict):
        return True
    lo = _safe_float(condition.get("min"), None)
    hi = _safe_float(condition.get("max"), None)
    if lo is not None and value < lo:
        return False
    if hi is not None and value > hi:
        return False
    return True


def _moving_average(close_series: Any, window: int) -> float | None:
    if not isinstance(close_series, list) or len(close_series) < window:
        return None
    vals = [_safe_float(item.get("close"), 0.0) for item in close_series if isinstance(item, dict)]
    if len(vals) < window:
        return None
    return float(sum(vals[-window:]) / window)


def _is_numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _append_backtest_result_payload(result: ShadowBacktestResult, output_dir: str | Path | None = None) -> None:
    if output_dir is None:
        return
    path = Path(output_dir) / "shadow_backtest_result.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(__import__("json").dumps(asdict(result), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
