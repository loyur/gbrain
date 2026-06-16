import json
import math
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Any

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.core.normalization import normalize_ts_code

BULL_STOCK_FACTORS_PATH = PROJECT_ROOT / "data" / "bull_stock_factors.jsonl"


@dataclass
class PriceVolumeBar:
    trade_date: date
    close: float
    vol: float


def _safe_mean(values: list[float]) -> float:
    cleaned = [v for v in values if v is not None]
    return mean(cleaned) if cleaned else 0.0


def _moving_average(values: list[float], window: int) -> float:
    if len(values) < window:
        return 0.0
    return _safe_mean(values[-window:])


def _consecutive_up_days(closes: list[float]) -> int:
    streak = 0
    for idx in range(len(closes) - 1, 0, -1):
        if closes[idx] > closes[idx - 1]:
            streak += 1
            continue
        break
    return streak


def _slope_and_r2(values: list[float]) -> tuple[float, float]:
    if len(values) < 5:
        return 0.0, 0.0

    xs = list(range(len(values)))
    x_mean = _safe_mean(xs)
    y_mean = _safe_mean(values)

    numerator = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, values))
    denominator = sum((x - x_mean) ** 2 for x in xs)
    if denominator == 0:
        return 0.0, 0.0

    slope = numerator / denominator
    intercept = y_mean - slope * x_mean
    ss_tot = sum((y - y_mean) ** 2 for y in values)
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, values))
    r2 = 1.0 - ss_res / ss_tot if ss_tot else 0.0
    return slope, max(0.0, min(1.0, r2))


def _annualized_volatility(closes: list[float], window: int = 20) -> float:
    if len(closes) < window + 1:
        return 0.0
    sample = closes[-(window + 1) :]
    returns = []
    for idx in range(1, len(sample)):
        if sample[idx - 1] <= 0 or sample[idx] <= 0:
            continue
        returns.append(math.log(sample[idx] / sample[idx - 1]))
    if len(returns) < 2:
        return 0.0
    avg = _safe_mean(returns)
    variance = sum((item - avg) ** 2 for item in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(252)


def fetch_top_bull_candidates(
    conn: psycopg.Connection,
    lookback_days: int = 60,
    top_n: int = 150,
    as_of_date: date | None = None,
) -> list[dict[str, float | int | str]]:
    end_date = as_of_date or date.today()
    if isinstance(end_date, str):
        end_date_dt = datetime.strptime(end_date, "%Y%m%d").date()
    else:
        end_date_dt = end_date
    end_date_str = end_date_dt.strftime("%Y%m%d")
    start_date_str = (end_date_dt - timedelta(days=lookback_days)).strftime("%Y%m%d")
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH ranked AS (
                SELECT
                    ts_code,
                    MAX(close) OVER (PARTITION BY ts_code) AS max_close,
                    MIN(close) OVER (PARTITION BY ts_code) AS min_close
                FROM public.stock_daily
                WHERE trade_date >= %s
                  AND trade_date <= %s
            )
            SELECT DISTINCT ts_code, max_close / NULLIF(min_close, 0) AS range_ratio
            FROM ranked
            WHERE max_close IS NOT NULL AND min_close IS NOT NULL
            ORDER BY range_ratio DESC NULLS LAST, ts_code
            LIMIT %s
            """,
            (start_date_str, end_date_str, top_n),
        )
        rows = cur.fetchall()

    payload: list[dict[str, float | int | str]] = []
    for rank, row in enumerate(rows, start=1):
        payload.append(
            {
                "ts_code": str(row[0]),
                "bull_rank": rank,
                "range_ratio": round(float(row[1] or 0.0), 6),
            }
        )
    return payload


def fetch_price_volume_series(
    conn: psycopg.Connection,
    ts_code: str,
    lookback_days: int = 60,
    as_of_date: date | None = None,
) -> list[PriceVolumeBar]:
    ts_code = normalize_ts_code(ts_code) or str(ts_code or "").strip().upper()
    end_date = as_of_date or date.today()
    if isinstance(end_date, str):
        end_date_dt = datetime.strptime(end_date, '%Y%m%d').date()
    else:
        end_date_dt = end_date
    end_date_str = end_date_dt.strftime('%Y%m%d')
    with conn.cursor() as cur:
        sql = """
            SELECT trade_date, close, COALESCE(vol, 0)
            FROM public.stock_daily
            WHERE ts_code = %(ts_code)s
              AND trade_date <= %(end_date)s
            ORDER BY trade_date DESC
            LIMIT %(limit)s
        """
        params = {"ts_code": ts_code, "end_date": end_date_str, "limit": lookback_days}
        cur.execute(sql, params)
        rows = cur.fetchall()

    bars = [
        PriceVolumeBar(
            trade_date=row[0],
            close=float(row[1]),
            vol=float(row[2] or 0.0),
        )
        for row in rows
    ]
    bars.reverse()
    return bars


def fetch_concept_map(conn: psycopg.Connection) -> dict[str, list[str]]:
    """获取股票概念映射。"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT code, name
            FROM public.stock_concept
            WHERE name IS NOT NULL
        """)
        rows = cur.fetchall()

    concept_map: dict[str, list[str]] = {}
    for ts_code, concept in rows:
        concept_map.setdefault(ts_code, []).append(concept)
    return concept_map


def load_bull_stock_factors(path: Path | None = None) -> list[dict]:
    """加载牛股因子样本库。"""
    path = path or BULL_STOCK_FACTORS_PATH
    if not path.exists():
        return []

    factors = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                factors.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return factors


def analyze_stock_features(
    bars: list[PriceVolumeBar],
    concepts: list[str] | None = None,
    bull_factors: list[dict] | None = None,
) -> dict[str, Any]:
    """分析股票特征，返回特征字典。"""
    if len(bars) < 20:
        return {"error": "数据不足", "bars_count": len(bars)}

    closes = [b.close for b in bars]
    volumes = [b.vol for b in bars]

    # 基础统计
    avg_close = _safe_mean(closes)
    avg_vol = _safe_mean(volumes)

    # 趋势计算
    if len(closes) >= 5:
        m5 = _safe_mean(closes[-5:])
    else:
        m5 = avg_close

    if len(closes) >= 10:
        m10 = _safe_mean(closes[-10:])
    else:
        m10 = avg_close

    if len(closes) >= 20:
        m20 = _safe_mean(closes[-20:])
    else:
        m20 = avg_close

    # 最新价格
    latest_close = closes[-1] if closes else 0.0

    # 趋势强度
    trend_strength = 0.0
    if m20 > 0:
        trend_strength = (latest_close - m20) / m20 * 100

    # 乖离率
    deviation = 0.0
    if m20 > 0:
        deviation = (latest_close - m20) / m20 * 100

    # 成交量变化
    vol_change = 0.0
    if len(volumes) >= 5 and avg_vol > 0:
        recent_vol = _safe_mean(volumes[-5:])
        vol_change = (recent_vol - avg_vol) / avg_vol * 100

    # 20日收益
    return_20d = 0.0
    if len(closes) >= 20 and closes[-20] > 0:
        return_20d = (latest_close - closes[-20]) / closes[-20] * 100

    # 概念匹配
    concept_match = 0.0
    if concepts and bull_factors:
        concept_set = set(concepts)
        for factor in bull_factors:
            factor_concepts = factor.get("concepts", [])
            if any(c in concept_set for c in factor_concepts):
                concept_match += 1.0

    return {
        "avg_close": avg_close,
        "avg_vol": avg_vol,
        "m5": m5,
        "m10": m10,
        "m20": m20,
        "latest_close": latest_close,
        "trend_strength": trend_strength,
        "deviation": deviation,
        "vol_change": vol_change,
        "return_20d": return_20d,
        "concept_match": concept_match,
        "concepts": concepts or [],
        "bars_count": len(bars),
    }


def _analyze_bull_library_features(
    ts_code: str,
    records: list[PriceVolumeBar],
    concepts: list[str] | None = None,
    sector_strength: float = 0.0,
    bull_rank: int | None = None,
    range_ratio: float | None = None,
) -> dict[str, object]:
    """按旧版 JSONL schema 生成牛股样本特征，供 trending_score 消费。"""
    closes = [bar.close for bar in records]
    vols = [bar.vol for bar in records]
    labels: list[str] = []

    ma5 = _moving_average(closes, 5)
    ma10 = _moving_average(closes, 10)
    ma20 = _moving_average(closes, 20)
    ma30 = _moving_average(closes, 30)

    ma_bullish = all(value > 0 for value in (ma5, ma10, ma20, ma30)) and ma5 > ma10 > ma20 > ma30
    if ma_bullish:
        labels.append("ma_bullish")

    breakout_window = min(60, max(5, len(closes) - 1))
    previous_high = max(closes[-(breakout_window + 1) : -1], default=0.0) if len(closes) > 1 else 0.0
    breakout_new_high = previous_high > 0 and closes[-1] >= previous_high
    if breakout_new_high:
        labels.append("breakout_new_high")

    recent_vol = _safe_mean(vols[-5:])
    base_vol = _safe_mean(vols[-10:-5] or vols[-10:])
    volume_confirmation = recent_vol > 0 and base_vol > 0 and recent_vol >= base_vol * 1.2 and closes[-1] >= ma10
    if volume_confirmation:
        labels.append("volume_confirmation")

    channel_window = closes[-20:] if len(closes) >= 20 else closes
    slope, r2 = _slope_and_r2(channel_window)
    rising_channel = slope > 0 and r2 >= 0.6
    if rising_channel:
        labels.append("rising_channel")

    up_streak = _consecutive_up_days(closes)
    if up_streak >= 3:
        labels.append("up_streak")

    volatility = _annualized_volatility(closes)
    if 0 < volatility <= 0.35:
        labels.append("low_volatility")
    elif volatility >= 0.6:
        labels.append("high_volatility")

    if sector_strength >= 0.6:
        labels.append("hot_sector")

    score = 0.0
    score += 18.0 if ma_bullish else 0.0
    score += 18.0 if breakout_new_high else 0.0
    score += 14.0 if volume_confirmation else 0.0
    score += 14.0 if rising_channel else 0.0
    score += min(12.0, up_streak * 2.5)
    score += max(0.0, min(12.0, ((range_ratio or 1.0) - 1.0) * 18.0))
    score += max(0.0, min(12.0, sector_strength * 12.0))
    if volatility > 0:
        score += max(0.0, min(8.0, (0.5 - abs(volatility - 0.3)) * 20.0))

    concepts = concepts or ["NA"]
    return {
        "ts_code": ts_code,
        "feature_tags": labels,
        "sectors": concepts,
        "bull_score": round(max(0.0, min(100.0, score)), 2),
        "bull_rank": bull_rank,
        "range_ratio": round(float(range_ratio or 0.0), 6),
        "sector_strength": round(sector_strength, 4),
        "streak_days": up_streak,
        "volatility": round(volatility, 4),
        "ma_alignment": {
            "ma5": round(ma5, 4),
            "ma10": round(ma10, 4),
            "ma20": round(ma20, 4),
            "ma30": round(ma30, 4),
        },
    }


def build_bull_factor_library(as_of_date: date | None = None) -> list[dict[str, object]]:
    """构建牛股因子样本库。"""
    with psycopg.connect(get_db_url()) as conn:
        ranked = fetch_top_bull_candidates(conn, as_of_date=as_of_date)
        concept_map = fetch_concept_map(conn)

        concept_counter: Counter[str] = Counter()
        for item in ranked:
            ts_code = str(item["ts_code"])
            concepts = concept_map.get(ts_code, ["NA"])
            concept_counter.update([concept for concept in concepts if concept != "NA"])

        strongest_count = max(concept_counter.values(), default=0)
        factors: list[dict[str, object]] = []
        for item in ranked:
            ts_code = str(item["ts_code"])
            records = fetch_price_volume_series(conn, ts_code=ts_code, lookback_days=60, as_of_date=as_of_date)
            if len(records) < 20:
                continue

            concepts = concept_map.get(ts_code, ["NA"])
            strength = 0.0
            if strongest_count > 0:
                concept_strengths = [
                    concept_counter.get(concept, 0) / strongest_count
                    for concept in concepts
                    if concept != "NA"
                ]
                strength = max(concept_strengths, default=0.0)

            factors.append(
                _analyze_bull_library_features(
                    ts_code=ts_code,
                    records=records,
                    concepts=concepts,
                    sector_strength=strength,
                    bull_rank=int(item["bull_rank"]),
                    range_ratio=float(item["range_ratio"]),
                )
            )
    return factors


def write_bull_stock_factors(
    factors: list[dict[str, object]],
    path: Path | None = None,
) -> Path:
    """写入牛股因子样本库 JSONL。"""
    output_path = path or BULL_STOCK_FACTORS_PATH
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(json.dumps(item, ensure_ascii=False) for item in factors)
    if content:
        content += "\n"
    output_path.write_text(content, encoding="utf-8")
    return output_path


def main() -> int:
    factors = build_bull_factor_library()
    output_path = write_bull_stock_factors(factors)
    print(f"bull factors updated: {len(factors)} -> {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
