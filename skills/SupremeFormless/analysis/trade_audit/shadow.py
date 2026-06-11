# -*- coding: utf-8 -*-
"""从交易轮次抽取 Shadow Account 画像与规则。"""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
import sys

from statistics import median

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from skills.SupremeFormless.core.settings import get_db_url

from .shadow_models import ShadowProfile, ShadowRule

logger = logging.getLogger(__name__)

MIN_PROFITABLE_ROUNDTRIPS = 5
MAX_RULES = 5
MIN_CLUSTER_SUPPORT = 2
DEFAULT_HOLDING_MIN = 1
DEFAULT_HOLDING_MAX = 60


def analyze_shadow(trades: list[dict] | None = None) -> dict:
    """分析已平仓 roundtrip，输出完整 shadow profile 与兼容摘要。"""
    profile = build_shadow_profile(trades)
    if profile is None:
        return {
            "shadow_profile": None,
            "status": "insufficient_data",
            "rules": [],
            "note": "数据不足，无法提取影子账户模式",
        }

    return {
        "shadow_profile": profile.to_dict(),
        "status": "ok",
        "profit_roundtrips": profile.profitable_roundtrips,
        "total_roundtrips": profile.total_roundtrips,
        "rules": [rule.to_dict() for rule in profile.rules],
        "coverage": round(sum(rule.coverage_rate for rule in profile.rules), 4),
        "preferred_markets": list(profile.preferred_markets),
    }


def build_shadow_profile(trades: list[dict] | None = None) -> ShadowProfile | None:
    """直接构建 ShadowProfile；返回 None 表示无法形成有效画像。"""
    from . import roundtrip

    roundtrips = list(trades) if trades else roundtrip.build_roundtrips(8000)
    if not roundtrips:
        return None

    profitable = [rt for rt in roundtrips if _safe_float(rt.get("pnl_pct"), 0.0) > 0]
    if len(profitable) < MIN_PROFITABLE_ROUNDTRIPS:
        logger.info("盈利 roundtrip 数不足：%d（需 >= %d）", len(profitable), MIN_PROFITABLE_ROUNDTRIPS)
        return None

    metadata = _build_stock_metadata([rt.get("ts_code", "") for rt in profitable])
    features = _build_features_df(profitable, metadata)
    if features.empty:
        return None

    rules = _extract_rules(features)
    if not rules:
        return None

    hold_days = sorted(_safe_float(r.get("holding_days"), 0.0) for r in profitable)
    total = len(roundtrips)
    typical_holding_days = (
        round(float(median(hold_days)), 2) if hold_days else 0.0,
        round(float(np.quantile(hold_days, 0.75)), 2) if hold_days else 0.0,
    )
    all_markets = Counter(
        entry.get("market", "other") for entry in features.to_dict("records")
    )
    preferred_markets = tuple([item for item, _ in all_markets.most_common()])

    min_date = min(_safe_string(r.get("entry_date")) for r in roundtrips)
    max_date = max(_safe_string(r.get("exit_date")) for r in roundtrips)
    date_range = (min_date, max_date)

    return ShadowProfile(
        shadow_id=_new_shadow_id(),
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        profitable_roundtrips=len(profitable),
        total_roundtrips=total,
        date_range=date_range,
        rules=tuple(rules),
        preferred_markets=preferred_markets,
        typical_holding_days=typical_holding_days,
    )


def _extract_rules(features: "np.ndarray | object") -> list[ShadowRule]:
    import pandas as pd  # type: ignore

    if not hasattr(features, "empty"):
        return []
    if len(features) == 0:
        return []
    if len(features) < MIN_CLUSTER_SUPPORT:
        return [_rule_from_cluster(features, 1, len(features))]

    try:
        labels = _auto_cluster(features)
    except Exception as exc:  # pragma: no cover
        logger.warning("KMeans 聚类失败，回退单规则: %s", exc)
        return [_rule_from_cluster(features, 1, len(features))]

    out: list[ShadowRule] = []
    total = len(features)
    for idx in sorted(set(labels)):
        cluster = features.loc[labels == idx]
        if cluster.empty:
            continue
        if len(cluster) < MIN_CLUSTER_SUPPORT:
            continue
        out.append(_rule_from_cluster(cluster, len(out) + 1, total))
        if len(out) >= MAX_RULES:
            break

    if not out:
        out = [_rule_from_cluster(features, 1, total)]
    return out


def _build_features_df(roundtrips: list[dict], metadata: dict[str, dict[str, float]]) -> "np.ndarray":
    import pandas as pd  # type: ignore

    rows: list[dict[str, float | int | str]] = []
    for rt in roundtrips:
        entry = _safe_string(rt.get("entry_date"))
        exit_date = _safe_string(rt.get("exit_date"))
        if not entry or not exit_date:
            continue
        hold = _safe_float(rt.get("hold_days"), 0.0)
        code = _safe_string(rt.get("ts_code"))
        meta = metadata.get(code, {})
        market_bucket = str(meta.get("market_cap_bucket", "其他"))
        direction = str(rt.get("direction") or "long").lower()
        direction_code = 1 if direction.startswith("long") or direction in {"买入", "buy"} else -1
        weekday = _parse_weekday(entry)
        hour = _parse_hour(entry)

        rows.append(
            {
                "ts_code": code,
                "market": str(meta.get("market", "A")),
                "holding_days": max(1.0, hold),
                "pnl_pct": _safe_float(rt.get("pnl_pct"), 0.0),
                "entry_hour": hour,
                "entry_weekday": weekday,
                "direction": direction_code,
                "market_cap_bucket": _bucket_to_score(market_bucket),
                "entry_condition_bucket": market_bucket,
            }
        )

    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows)


def _auto_cluster(features: "np.ndarray | object") -> np.ndarray:
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score
    from sklearn.preprocessing import StandardScaler

    import pandas as pd  # type: ignore

    if not hasattr(features, "empty") or features.empty:
        return np.zeros(len(features), dtype=int)

    X = features[
        ["holding_days", "pnl_pct", "entry_hour", "entry_weekday", "direction", "market_cap_bucket"]
    ].astype(float).to_numpy()
    if len(X) < 3:
        return np.zeros(len(X), dtype=int)

    scaled = StandardScaler().fit_transform(X)
    best_k = 2
    best_score = -1.0
    max_k = min(5, len(features) - 1)

    for k in range(2, max_k + 1):
        model = KMeans(n_clusters=k, n_init=5, random_state=42).fit(scaled)
        labels = model.labels_
        if len(set(labels)) < 2:
            continue
        score = silhouette_score(scaled, labels)
        if score > best_score:
            best_k = k
            best_score = score

    return KMeans(n_clusters=best_k, n_init=5, random_state=42).fit_predict(scaled)


def _rule_from_cluster(cluster: "np.ndarray | object", rule_index: int, total_profitable: int) -> ShadowRule:
    import pandas as pd  # type: ignore

    if not hasattr(cluster, "__len__") or len(cluster) == 0:
        return _fallback_rule(rule_index)

    hold_min, hold_max = _quantile_span(cluster["holding_days"], 0.10, 0.90, clamp=(DEFAULT_HOLDING_MIN, DEFAULT_HOLDING_MAX))
    hour_min, hour_max = _quantile_span(cluster["entry_hour"], 0.10, 0.90, clamp=(9, 15))
    weekday_min, weekday_max = _quantile_span(cluster["entry_weekday"], 0.10, 0.90, clamp=(0, 4))
    pnl_min, pnl_max = _quantile_span(cluster["pnl_pct"], 0.10, 0.90, clamp=(-100.0, 10000.0))
    market = _dominant(cluster["market"].tolist())
    bucket = _dominant(cluster["entry_condition_bucket"].tolist())
    direction_score = _dominant(cluster["direction"].tolist())

    entry_condition = {
        "market": market,
        "market_cap_bucket": bucket,
        "entry_hour": {"min": int(hour_min), "max": int(hour_max)},
        "entry_weekday": {"min": int(weekday_min), "max": int(weekday_max)},
        "direction": direction_score,
    }
    exit_condition = {
        "holding_days": {"min": int(hold_min), "max": int(hold_max)},
        "pnl_pct": {"min": round(float(pnl_min), 2), "max": round(float(pnl_max), 2)},
    }
    support = int(len(cluster))
    coverage = round(support / max(total_profitable, 1), 4)
    low, high = int(hold_min), int(hold_max)
    return ShadowRule(
        rule_id=f"R{rule_index}",
        human_text=_translate_rule(low, high),
        entry_condition=entry_condition,
        exit_condition=exit_condition,
        holding_days_range=(low, high),
        support_count=support,
        coverage_rate=coverage,
        weight=1.0,
    )


def _fallback_rule(rule_index: int) -> ShadowRule:
    return ShadowRule(
        rule_id=f"R{rule_index}",
        human_text=_translate_rule(3, 5),
        entry_condition={"market": "A", "entry_hour": {"min": 9, "max": 15}},
        exit_condition={"holding_days": {"min": 3, "max": 5}},
        holding_days_range=(3, 5),
        support_count=1,
        coverage_rate=0.0,
        weight=1.0,
    )


def _quantile_span(
    values: Iterable[float | int | None] | "np.ndarray",
    q_lo: float,
    q_hi: float,
    *,
    clamp: tuple[int, int],
) -> tuple[int, int]:
    arr = np.array([_safe_float(v, 0.0) for v in values], dtype=float)
    if arr.size == 0:
        lo = clamp[0]
        hi = clamp[1]
    else:
        lo = int(max(clamp[0], round(float(np.quantile(arr, q_lo)))))
        hi = int(max(clamp[0], min(clamp[1], round(float(np.quantile(arr, q_hi))))))
    if hi < lo:
        lo, hi = clamp[0], clamp[1]
    return lo, hi

def _translate_rule(hold_min: int, hold_max: int) -> str:
    return f"开盘冲高买入，持有{hold_min}-{hold_max}天"


def _dominant(values: Iterable[float | str | int]) -> str:
    cnt = Counter(values)
    if not cnt:
        return "other"
    return str(cnt.most_common(1)[0][0])


def _build_stock_metadata(codes: list[str]) -> dict[str, dict[str, float]]:
    if not codes:
        return {}
    unique = sorted({_normalize_code(code) for code in codes if code})
    if not unique:
        return {}
    out: dict[str, dict[str, float]] = {}
    try:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT ts_code
                    FROM stock_basic
                    WHERE ts_code = ANY(%s)
                    """,
                    (unique,),
                )
                for row in cur.fetchall():
                    code = _safe_string(row.get("ts_code"))
                    if not code:
                        continue
                    market = _guess_market(code)
                    market_cap_bucket = "中盘"
                    out[code] = {"market": market, "market_cap_bucket": market_cap_bucket}
    except Exception:
        # 依赖 stock_basic 失败时，按代码前缀推断市场，市值按中性桶
        out = {code: {"market": _guess_market(code), "market_cap_bucket": "中盘"} for code in unique}
    return out


def _bucket_to_score(bucket: str) -> int:
    mapping = {"超小盘": 0, "小盘": 1, "中盘": 2, "大盘": 3, "超大盘": 4}
    return mapping.get(str(bucket), 2)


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


def _guess_market(code: str) -> str:
    if code.startswith("6"):
        return "SH"
    if code.startswith(("3", "0")):
        return "SZ"
    return "BJ"


def _parse_hour(value: str) -> int:
    dt = _parse_datetime(value)
    if dt is None:
        return 9
    return dt.hour or 9


def _parse_weekday(value: str) -> int:
    dt = _parse_datetime(value)
    if dt is None:
        return 0
    return dt.weekday()


def _parse_datetime(value: object) -> datetime | None:
    if not value:
        return None
    text = str(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        pass
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt)
        except Exception:
            continue
    return None


def _safe_float(value: object, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_string(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _normalize_code(code: str) -> str:
    text = str(code or "").strip().upper()
    if "." in text:
        return text
    if text.isdigit() and len(text) == 6:
        market = "SH" if text.startswith("6") else "BJ" if text.startswith(("4", "8")) else "SZ"
        return f"{text}.{market}"
    return text


def _new_shadow_id() -> str:
    return f"shadow_{uuid.uuid4().hex[:8]}"
