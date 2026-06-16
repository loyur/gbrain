# -*- coding: utf-8 -*-
"""影子规则每日扫描：对推荐/候选池进行开盘前打分匹配。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url

from .shadow import analyze_shadow
from .shadow_models import ShadowProfile, ShadowRule


def scan_today_signals(
    profile: ShadowProfile | None = None,
    *,
    target_date: str | date | None = None,
    include_candidates: bool = True,
    max_score: float = 100.0,
) -> list[dict[str, Any]]:
    """扫描今日推荐/候选池，返回命中的规则信号。"""
    if target_date is None:
        target = date.today()
    elif isinstance(target_date, date):
        target = target_date
    else:
        target = datetime.strptime(str(target_date), "%Y-%m-%d").date()

    profile_obj = profile or _load_shadow_profile()
    if not profile_obj:
        return []
    if not profile_obj.rules:
        return []

    candidates = _load_candidates(include_candidates=include_candidates)
    if not candidates:
        return []

    signals: list[dict[str, Any]] = []
    for item in candidates:
        code = item["ts_code"]
        name = item["name"]
        series = _load_symbol_series(code, target)
        features = _extract_features(series, target) if series is not None and not series.empty else {}
        for rule in profile_obj.rules:
            if not _rule_matches_stock(rule, item, features, target):
                continue
            score = _rule_score(rule, features)
            signals.append(
                {
                    "symbol": code,
                    "name": name,
                    "rule_id": rule.rule_id,
                    "rule_text": rule.human_text,
                    "score": min(max(score, 0.0), max_score),
                    "reason": f"{rule.rule_id} 今日满足入场条件（{rule.human_text}）",
                    "ts_code": code,
                }
            )

    signals.sort(key=lambda item: item["score"], reverse=True)
    dedup = {}
    for signal in signals:
        key = signal["symbol"]
        if key not in dedup:
            dedup[key] = signal
    return list(dedup.values())


def _load_shadow_profile() -> ShadowProfile | None:
    payload = analyze_shadow()
    shadow_profile = payload.get("shadow_profile")
    if not shadow_profile:
        return None
    rules: list[ShadowRule] = []
    for item in shadow_profile.get("rules", []):
        rules.append(
            ShadowRule(
                rule_id=str(item["rule_id"]),
                human_text=str(item["human_text"]),
                entry_condition=dict(item.get("entry_condition", {})),
                exit_condition=dict(item.get("exit_condition", {})),
                holding_days_range=tuple(item["holding_days_range"]),
                support_count=int(item["support_count"]),
                coverage_rate=float(item["coverage_rate"]),
                weight=float(item.get("weight", 1.0)),
            )
        )
    return ShadowProfile(
        shadow_id=str(shadow_profile["shadow_id"]),
        created_at=str(shadow_profile["created_at"]),
        profitable_roundtrips=int(shadow_profile["profitable_roundtrips"]),
        total_roundtrips=int(shadow_profile["total_roundtrips"]),
        date_range=tuple(shadow_profile["date_range"]),
        rules=tuple(rules),
        preferred_markets=tuple(shadow_profile.get("preferred_markets", [])),
        typical_holding_days=tuple(shadow_profile.get("typical_holding_days", [0.0, 0.0])),
    )


def _load_candidates(include_candidates: bool = True) -> list[dict[str, str]]:
    codes = {}
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    SELECT ts_code, name
                    FROM public.pool_recommend
                    WHERE COALESCE(active, true) = true
                    """
                )
                for row in cur.fetchall():
                    code = str(row.get("ts_code") or "").strip().upper()
                    name = str(row.get("name") or code)
                    if code:
                        codes[code] = name
            except Exception:
                pass

            if include_candidates:
                try:
                    cur.execute(
                        """
                        SELECT ts_code, name
                        FROM public.pool_candidate
                        """
                    )
                    for row in cur.fetchall():
                        code = str(row.get("ts_code") or "").strip().upper()
                        name = str(row.get("name") or code)
                        if code:
                            codes.setdefault(code, name)
                except Exception:
                    pass

    stock_meta = _load_stock_metadata(list(codes.keys()))
    return [
        {
            "ts_code": code,
            "name": name,
            "market": stock_meta.get(code, {}).get("market", _market_from_code(code)),
            "market_cap_bucket": stock_meta.get(code, {}).get("market_cap_bucket", "中盘"),
        }
        for code, name in codes.items()
    ]


def _load_symbol_series(code: str, target_date: date) -> pd.DataFrame | None:
    end = str(target_date)
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT trade_date, open, high, low, close, vol
                FROM public.stock_daily
                WHERE ts_code = %s
                  AND trade_date <= %s
                ORDER BY trade_date DESC
                LIMIT 60
                """,
                (code, end),
            )
            rows = cur.fetchall()
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values("trade_date").reset_index(drop=True)
    return df


def _extract_features(df: pd.DataFrame, target_date: date) -> dict[str, float]:
    if df.empty or len(df) < 5:
        return {}
    close = pd.to_numeric(df["close"], errors="coerce").astype(float)
    if close.isna().all():
        return {}
    close5 = close.tail(5).mean()
    close20 = close.tail(20).mean() if len(close) >= 20 else close.mean()
    close_now = close.iloc[-1]
    vol = pd.to_numeric(df.get("vol"), errors="coerce").astype(float).fillna(0)
    volume_mean = vol.tail(20).mean() if len(vol) >= 20 else max(vol.mean(), 1.0)
    volume_ratio = float(vol.iloc[-1] / max(volume_mean, 1.0))
    momentum_5 = float(close_now / max(close.iloc[-2], 1e-6) - 1) if len(close) >= 2 else 0.0
    return {
        "close": close_now,
        "ma5": float(close5),
        "ma20": float(close20),
        "momentum_5d": momentum_5,
        "volume_ratio": volume_ratio,
        "trade_weekday": target_date.weekday(),
        "trade_hour": 9,
        "close_above_ma20": float(close_now > close20),
    }


def _rule_matches_stock(
    rule: ShadowRule,
    stock: dict[str, str],
    features: dict[str, float],
    target_date: date,
) -> bool:
    if not features:
        return False
    entry = rule.entry_condition or {}
    if not _condition_match(item=stock.get("market"), cond=entry.get("market")):
        return False
    if entry.get("market_cap_bucket") and not _condition_match(
        item=stock.get("market_cap_bucket"), cond=entry.get("market_cap_bucket")
    ):
        return False

    lo, hi = _condition_to_range(entry.get("entry_weekday"), default=(0, 6))
    if lo > target_date.weekday() or hi < target_date.weekday():
        return False
    lo, hi = _condition_to_range(entry.get("entry_hour"), default=(9, 9))
    if lo > float(features.get("trade_hour", 9)) or hi < float(features.get("trade_hour", 9)):
        return False
    if not _feature_ok(features.get("momentum_5d", 0.0), entry.get("momentum_5d")):
        # 不满足规则则尝试 fallback
        if features.get("close_above_ma20") <= 0 or features.get("momentum_5d", 0.0) <= 0:
            return False
    return True


def _rule_score(rule: ShadowRule, features: dict[str, float]) -> float:
    base = float(rule.weight) * 30.0
    momentum = float(features.get("momentum_5d", 0.0))
    vol_ratio = float(features.get("volume_ratio", 1.0))
    if momentum > 0:
        base += min(momentum * 200, 20.0)
    if vol_ratio >= 1.2:
        base += 10.0
    if features.get("close_above_ma20", 0.0) > 0:
        base += 15.0
    if rule.coverage_rate > 0:
        base += 35.0 * float(rule.coverage_rate)
    return base


def _condition_to_range(condition: Any, default: tuple[int, int]) -> tuple[int, int]:
    if not isinstance(condition, dict):
        return default
    lo = int(float(condition.get("min", default[0])))
    hi = int(float(condition.get("max", default[1])))
    return lo, hi


def _condition_match(item: Any, cond: Any) -> bool:
    if cond is None:
        return True
    if isinstance(cond, str):
        return str(item).strip().lower() == cond.strip().lower()
    if isinstance(cond, dict):
        if item is None:
            return False
        value = str(item).strip().lower()
        allowed = str(cond.get("value", "")).strip().lower()
        return not allowed or value == allowed
    return True

def _feature_ok(value: float, condition: Any) -> bool:
    if not isinstance(condition, dict):
        return True
    lo = float(condition.get("min", value - 1))
    hi = float(condition.get("max", value + 1))
    return lo <= value <= hi


def _market_from_code(code: str) -> str:
    text = str(code).strip().upper()
    if text.startswith("6"):
        return "SH"
    if text.startswith(("0", "2", "3")):
        return "SZ"
    return "BJ"


def _load_stock_metadata(codes: list[str]) -> dict[str, dict[str, str]]:
    if not codes:
        return {}
    uniq = sorted({_normalize_code(code) for code in codes if code})
    if not uniq:
        return {}
    out: dict[str, dict[str, str]] = {}
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ts_code
                FROM stock_basic
                WHERE ts_code = ANY(%s)
                """,
                (uniq,),
            )
            for row in cur.fetchall():
                code = _normalize_code(row.get("ts_code", ""))
                if not code:
                    continue
                out[code] = {
                    "market": _market_from_code(code),
                    "market_cap_bucket": _bucket_market_cap(None),
                }
    return out


def _bucket_market_cap(value: float | None) -> str:
    if value is None:
        return "中盘"
    if value < 5e9:
        return "超小盘"
    if value < 2e10:
        return "小盘"
    if value < 1e11:
        return "中盘"
    if value < 5e11:
        return "大盘"
    return "超大盘"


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


def _safe_float(value: object, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
