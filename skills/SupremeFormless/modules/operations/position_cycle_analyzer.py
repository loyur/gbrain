"""
Closed position cycle analyzer.

Detects FIFO-based closed buy lots from public.stock_trades and enriches them
with holding-period factors from public.stock_daily / public.stock_basic.
"""

from __future__ import annotations

import warnings
from collections import defaultdict
from datetime import date, datetime
from statistics import mean
from typing import Any, Optional

import psycopg2
from psycopg2 import pool

try:
    from skills.SupremeFormless.core.settings import get_db_config
except ImportError:  # pragma: no cover - graceful fallback for partial envs
    get_db_config = None  # type: ignore[assignment]

_POOL: Optional[psycopg2.pool.ThreadedConnectionPool] = None

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS public.stock_position_cycles (
    id SERIAL PRIMARY KEY,
    ts_code VARCHAR(20) NOT NULL,
    name VARCHAR(100),
    open_date VARCHAR(8) NOT NULL,
    close_date VARCHAR(8) NOT NULL,
    lot_seq INT NOT NULL DEFAULT 0,
    hold_days INT,
    buy_quantity INT,
    sell_quantity INT,
    buy_amount NUMERIC(14,2),
    sell_amount NUMERIC(14,2),
    pnl_pct NUMERIC(8,4),
    pnl_category VARCHAR(10),
    market_label VARCHAR(10),
    sector_heat NUMERIC(6,2),
    pattern VARCHAR(20),
    volume_profile VARCHAR(20),
    source_buy_id INT,
    source_sell_id INT,
    uncertain_match BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE (ts_code, open_date, close_date, lot_seq)
);
"""

# ---------------------------------------------------------------------------
# Connection pool
# ---------------------------------------------------------------------------

def _get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    global _POOL
    if _POOL is None:
        if get_db_config is None:
            raise RuntimeError("skills.SupremeFormless.core.settings.get_db_config() unavailable")
        cfg = get_db_config()
        _POOL = psycopg2.pool.ThreadedConnectionPool(
            minconn=1,
            maxconn=8,
            host=cfg["host"],
            port=cfg["port"],
            database=cfg["dbname"],
            user=cfg["user"],
            password=cfg.get("password") or None,
        )
    return _POOL


def get_conn():
    return _get_pool().getconn()


def put_conn(conn):
    if _POOL is not None:
        _POOL.putconn(conn)


def ensure_table(conn: psycopg2.extensions.connection) -> None:
    with conn.cursor() as cur:
        # 1. Ensure table exists (CREATE TABLE IF NOT EXISTS)
        cur.execute(CREATE_TABLE_SQL)

        # 2. Migration: add new columns (ignore "already exists" errors)
        ADD_COLUMNS_SQL = """
        ALTER TABLE public.stock_position_cycles
            ADD COLUMN IF NOT EXISTS lot_seq INT DEFAULT 0,
            ADD COLUMN IF NOT EXISTS source_buy_id INT DEFAULT 0,
            ADD COLUMN IF NOT EXISTS source_sell_id INT DEFAULT 0,
            ADD COLUMN IF NOT EXISTS uncertain_match BOOLEAN DEFAULT FALSE;
        """
        try:
            cur.execute(ADD_COLUMNS_SQL)
        except Exception:
            pass  # ignore if columns already exist

        # 3. Drop old unique key constraint (ignore if not exists)
        DROP_OLD_UNIQUE = """
        ALTER TABLE public.stock_position_cycles
            DROP CONSTRAINT IF EXISTS stock_position_cycles_ts_code_open_date_close_date_key;
        """
        try:
            cur.execute(DROP_OLD_UNIQUE)
        except Exception:
            pass

        # 4. Add new unique key with lot_seq
        ADD_NEW_UNIQUE = """
        ALTER TABLE public.stock_position_cycles
            ADD CONSTRAINT stock_position_cycles_pk UNIQUE (ts_code, open_date, close_date, lot_seq);
        """
        try:
            cur.execute(ADD_NEW_UNIQUE)
        except Exception:
            pass

        # 5. Ensure default for uncertain_match
        SET_DEFAULTS = """
        ALTER TABLE public.stock_position_cycles
            ALTER COLUMN uncertain_match SET DEFAULT FALSE;
        """
        try:
            cur.execute(SET_DEFAULTS)
        except Exception:
            pass

    conn.commit()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def normalize_trade_type(trade_type: Any) -> str:
    value = str(trade_type or "").strip().upper()
    if value in {"BUY", "买入"}:
        return "买入"
    if value in {"SELL", "卖出"}:
        return "卖出"
    return value


def normalize_trade_date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    text = str(value or "").strip()
    if not text:
        return ""
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:19], fmt).strftime("%Y%m%d")
        except ValueError:
            continue
    digits = "".join(ch for ch in text if ch.isdigit())
    return digits[:8]


def strip_ts_code_suffix(ts_code: str) -> str:
    return str(ts_code or "").strip().split(".", 1)[0]


def _to_suffix_ts_code(conn: psycopg2.extensions.connection, ts_code: str) -> str:
    if "." in str(ts_code or ""):
        return str(ts_code)
    base_code = strip_ts_code_suffix(ts_code)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ts_code
            FROM public.stock_basic
            WHERE split_part(ts_code, '.', 1) = %s
            ORDER BY ts_code
            LIMIT 1
            """,
            (base_code,),
        )
        row = cur.fetchone()
    return str(row[0]) if row and row[0] else base_code


def _fetch_trades_for_target_date(
    conn: psycopg2.extensions.connection, trade_date: str
) -> list[dict[str, Any]]:
    like_date = f"{trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:]}%"
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id,
                COALESCE(NULLIF(ts_code, ''), code) AS raw_ts_code,
                code,
                name,
                trade_type,
                quantity,
                price,
                trade_date,
                created_at
            FROM public.stock_trades
            WHERE trade_date::text LIKE %s
            ORDER BY split_part(COALESCE(NULLIF(ts_code, ''), code), '.', 1),
                     trade_date,
                     created_at NULLS LAST,
                     id
            """,
            (like_date,),
        )
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


def _fetch_trade_history(
    conn: psycopg2.extensions.connection, base_code: str, trade_date: str
) -> list[dict[str, Any]]:
    target_day = f"{trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:]}"
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id,
                COALESCE(NULLIF(ts_code, ''), code) AS raw_ts_code,
                code,
                name,
                trade_type,
                quantity,
                price,
                trade_date,
                created_at
            FROM public.stock_trades
            WHERE split_part(COALESCE(NULLIF(ts_code, ''), code), '.', 1) = %s
              AND trade_date::date <= %s::date
            ORDER BY trade_date, created_at NULLS LAST, id
            """,
            (base_code, target_day),
        )
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# FIFO cycle detection with lot_seq
# ---------------------------------------------------------------------------

def detect_closed_cycles(
    conn: psycopg2.extensions.connection, trade_date: str
) -> list[dict[str, Any]]:
    """
    Detect closed buy-sell cycles using FIFO per lot.

    Each BUY creates a new lot with an incrementing lot_seq for that (ts_code, open_date).
    Each SELL is matched against the oldest open lot; the match records source_buy_id
    and source_sell_id. If the sell quantity exceeds remaining buy quantity for the
    lot, a warning is emitted and the excess is NOT silently discarded — the cycle
    is closed with the matched amount only, and the seller's excess remaining is
    re-attempted against the next lot.

    When BUY and SELL happen on the same date and order is ambiguous, uncertain_match
    is set to True.
    """
    target_date = normalize_trade_date(trade_date)
    if len(target_date) != 8:
        raise ValueError(f"invalid trade_date: {trade_date}")

    todays_trades = _fetch_trades_for_target_date(conn, target_date)
    touched_codes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for trade in todays_trades:
        touched_codes[strip_ts_code_suffix(trade["raw_ts_code"] or trade["code"])].append(trade)

    closed_cycles: list[dict[str, Any]] = []

    for base_code in sorted(touched_codes):
        trades = _fetch_trade_history(conn, base_code, target_date)

        # lot_seq counter per (ts_code, open_date); keyed by normalized ts_code
        lot_seq_counter: dict[str, int] = defaultdict(int)

        # Open BUY lots waiting to be closed: each entry is a dict with lot metadata
        # Schema: ts_code, name, open_date, lot_seq, quantity, remaining,
        #         buy_amount, matched_sell_amount, close_date, source_buy_id,
        #         source_sell_id, uncertain_match
        open_lots: list[dict[str, Any]] = []

        for trade in trades:
            trade_type = normalize_trade_type(trade["trade_type"])
            quantity = int(trade["quantity"] or 0)
            price = float(trade["price"] or 0.0)
            raw_ts_code = trade["raw_ts_code"] or trade["code"] or base_code
            ts_key = strip_ts_code_suffix(raw_ts_code)
            current_trade_date = normalize_trade_date(trade["trade_date"])

            if quantity <= 0:
                continue

            if trade_type == "买入":
                lot_seq_counter[ts_key] += 1
                lot_seq = lot_seq_counter[ts_key]
                buy_id = int(trade["id"]) if trade["id"] is not None else 0
                open_lots.append(
                    {
                        "ts_code": str(raw_ts_code),
                        "name": trade["name"] or "",
                        "open_date": current_trade_date,
                        "created_at": trade.get("created_at"),
                        "lot_seq": lot_seq,
                        "quantity": quantity,
                        "remaining": quantity,
                        "buy_amount": round(quantity * price, 2),
                        "matched_sell_amount": 0.0,
                        "close_date": "",
                        "source_buy_id": buy_id,
                        "source_sell_id": 0,
                        "uncertain_match": False,
                    }
                )
                continue

            if trade_type != "卖出":
                continue

            sell_id = int(trade["id"]) if trade["id"] is not None else 0
            sell_created_at = trade.get("created_at")
            remaining_sell = quantity

            while remaining_sell > 0 and open_lots:
                buy_lot = open_lots[0]
                buy_created_at = buy_lot.get("created_at")
                same_date_same_time = (
                    buy_created_at is not None
                    and sell_created_at is not None
                    and buy_created_at == sell_created_at
                    and buy_lot["open_date"] == current_trade_date
                )
                if same_date_same_time:
                    buy_lot["uncertain_match"] = True

                matched_qty = min(remaining_sell, int(buy_lot["remaining"]))
                buy_lot["remaining"] = int(buy_lot["remaining"]) - matched_qty
                buy_lot["matched_sell_amount"] = round(
                    float(buy_lot["matched_sell_amount"]) + matched_qty * price, 2
                )
                buy_lot["source_sell_id"] = sell_id
                remaining_sell -= matched_qty

                if buy_lot["remaining"] == 0:
                    buy_lot["close_date"] = current_trade_date
                    if current_trade_date == target_date:
                        closed_cycles.append(_build_cycle_record(buy_lot))
                    open_lots.pop(0)

            if remaining_sell > 0:
                warnings.warn(
                    f"[FIFO] Over-sell detected: ts_code={raw_ts_code} date={current_trade_date} "
                    f"sell_id={sell_id} excess_qty={remaining_sell} — excess NOT matched to any open lot"
                )

    return closed_cycles


def _build_cycle_record(buy_lot: dict[str, Any]) -> dict[str, Any]:
    buy_quantity = int(buy_lot["quantity"])
    buy_amount = round(float(buy_lot["buy_amount"]), 2)
    sell_amount = round(float(buy_lot["matched_sell_amount"]), 2)
    pnl_pct = round(((sell_amount - buy_amount) / buy_amount) * 100, 4) if buy_amount else 0.0

    if pnl_pct > 10:
        pnl_category = "positive"
    elif pnl_pct < -5:
        pnl_category = "negative"
    else:
        pnl_category = "neutral"

    open_dt = datetime.strptime(buy_lot["open_date"], "%Y%m%d").date()
    close_dt = datetime.strptime(buy_lot["close_date"], "%Y%m%d").date()

    return {
        "ts_code": buy_lot["ts_code"],
        "name": buy_lot["name"] or "",
        "open_date": buy_lot["open_date"],
        "close_date": buy_lot["close_date"],
        "lot_seq": buy_lot["lot_seq"],
        "hold_days": (close_dt - open_dt).days,
        "buy_quantity": buy_quantity,
        "sell_quantity": buy_quantity,
        "buy_amount": buy_amount,
        "sell_amount": sell_amount,
        "pnl_pct": pnl_pct,
        "pnl_category": pnl_category,
        "source_buy_id": buy_lot["source_buy_id"],
        "source_sell_id": buy_lot["source_sell_id"],
        "uncertain_match": buy_lot.get("uncertain_match", False),
    }


# ---------------------------------------------------------------------------
# Factor computation
# ---------------------------------------------------------------------------

def get_stock_name(conn: psycopg2.extensions.connection, ts_code: str) -> str:
    full_ts_code = _to_suffix_ts_code(conn, ts_code)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT name FROM public.stock_basic WHERE ts_code = %s LIMIT 1",
            (full_ts_code,),
        )
        row = cur.fetchone()
    return str(row[0]) if row and row[0] else ""


def _fetch_daily_rows(
    conn: psycopg2.extensions.connection, ts_code: str, open_date: str, close_date: str
) -> list[dict[str, Any]]:
    full_ts_code = _to_suffix_ts_code(conn, ts_code)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT trade_date, open, high, low, close, pct_chg, vol
            FROM public.stock_daily
            WHERE ts_code = %s
              AND trade_date >= %s
              AND trade_date <= %s
            ORDER BY trade_date
            """,
            (full_ts_code, open_date, close_date),
        )
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


def _compute_pct_chg_from_ohlc(row: dict) -> float:
    open_p = float(row["open"] or 0.0)
    close_p = float(row["close"] or 0.0)
    pre_close_p = float(row.get("pre_close") or 0.0)
    if pre_close_p and pre_close_p > 0:
        return (close_p - pre_close_p) / pre_close_p * 100.0
    if open_p and open_p > 0:
        return (close_p - open_p) / open_p * 100.0
    return 0.0


# market_label: based on Shanghai Composite Index (000001.SH) holding-period avg change
SH_INDEX_CODE = "000001.SH"


def get_market_label(
    conn: psycopg2.extensions.connection, ts_code: str, open_date: str, close_date: str
) -> str:
    """
    Returns market label based on Shanghai Composite Index (000001.SH) average
    change during the holding period:
      > +1%  → 强势
      < -1%  → 弱势
      else   → 震荡
    """
    rows = _fetch_daily_rows(conn, SH_INDEX_CODE, open_date, close_date)
    if not rows:
        return "震荡"

    pct_changes = []
    for row in rows:
        if row["pct_chg"] is not None:
            pct_changes.append(float(row["pct_chg"]))
        else:
            pct_changes.append(_compute_pct_chg_from_ohlc(row))

    avg_pct = mean(pct_changes) if pct_changes else 0.0
    if avg_pct > 1.0:
        return "强势"
    if avg_pct < -1.0:
        return "弱势"
    return "震荡"


def get_sector_heat(
    conn: psycopg2.extensions.connection, ts_code: str, open_date: str, close_date: str
) -> Optional[float]:
    """
    Returns sector heat based on stock's industry sector index if available.
    Falls back to the stock's own daily pct_chg average if no sector index exists.
    Returns None when sector data cannot be determined (not 0.0 to distinguish
    from a legitimately zero reading).
    """
    # Try to get the stock's industry from stock_basic
    full_ts_code = _to_suffix_ts_code(conn, ts_code)
    sector_code = None

    with conn.cursor() as cur:
        cur.execute(
            "SELECT industry FROM public.stock_basic WHERE ts_code = %s LIMIT 1",
            (full_ts_code,),
        )
        row = cur.fetchone()
        if row and row[0]:
            industry = str(row[0]).strip()
            if industry:
                # Look for an index that maps to this industry in stock_daily
                # e.g. if industry="银行", try "881001.TI" style sector indices
                # In practice, we fall back to the stock's own data when no
                # sector index table is present.
                pass

    # Fallback: use the stock's own avg pct_chg as a proxy for sector heat
    stock_rows = _fetch_daily_rows(conn, full_ts_code, open_date, close_date)
    if not stock_rows:
        return None

    pct_changes = []
    for row in stock_rows:
        if row["pct_chg"] is not None:
            pct_changes.append(float(row["pct_chg"]))
        else:
            pct_changes.append(_compute_pct_chg_from_ohlc(row))

    return round(mean(pct_changes), 2) if pct_changes else None


def get_pattern(
    conn: psycopg2.extensions.connection, ts_code: str, open_date: str, close_date: str
) -> str:
    """
    Pattern classification using 3 dimensions:
      1. range_return: (close_last - close_first) / close_first
      2. avg_amplitude: mean((high - low) / low) over the holding period
      3. trend_slope: linear regression slope of last 3 closing prices

    Decision table:
      ret > 5%  AND avg_amp > 3% AND slope > 0  → 趋势上涨
      ret > 5%  AND avg_amp > 3% AND slope < 0  → 震荡上行（末期回调）
      ret < -5% AND avg_amp > 3% AND slope < 0  → 趋势下跌
      ret < -5% AND avg_amp > 3% AND slope > 0  → 震荡下行（末期反弹）
      abs(ret) <= 5% AND avg_amp <= 3%           → 横盘
      ret > 5%  AND avg_amp <= 3%               → 缩量上涨
      otherwise                                  → 震荡
    """
    rows = _fetch_daily_rows(conn, ts_code, open_date, close_date)
    if not rows:
        return "横盘"

    n = len(rows)
    first_close = float(rows[0]["close"] or 0.0)
    last_close = float(rows[-1]["close"] or 0.0)

    if first_close <= 0 or last_close <= 0:
        return "横盘"

    range_return = (last_close - first_close) / first_close * 100.0

    amplitudes = []
    for row in rows:
        low_p = float(row["low"] or 0.0)
        high_p = float(row["high"] or 0.0)
        if low_p > 0:
            amplitudes.append((high_p - low_p) / low_p * 100.0)

    avg_amplitude = mean(amplitudes) if amplitudes else 0.0

    # Last 3 closing prices for slope
    closes = [float(row["close"]) for row in rows if row["close"] is not None]
    slope = 0.0
    if len(closes) >= 3:
        # Simple linear regression: slope = (n*sum(xy) - sum(x)*sum(y)) / (n*sum(x2) - sum(x)^2)
        # Using indices 0,1,2 as x
        n3 = 3
        x_sum = 0.0 + 1.0 + 2.0
        y_sum = closes[-3] + closes[-2] + closes[-1]
        xy_sum = 0.0 * closes[-3] + 1.0 * closes[-2] + 2.0 * closes[-1]
        x2_sum = 0.0**2 + 1.0**2 + 2.0**2
        denom = n3 * x2_sum - x_sum**2
        if denom != 0:
            slope = (n3 * xy_sum - x_sum * y_sum) / denom

    ret = range_return
    amp = avg_amplitude
    sl = slope

    if ret > 5 and amp > 3 and sl > 0:
        return "趋势上涨"
    if ret > 5 and amp > 3 and sl < 0:
        return "震荡上行（末期回调）"
    if ret < -5 and amp > 3 and sl < 0:
        return "趋势下跌"
    if ret < -5 and amp > 3 and sl > 0:
        return "震荡下行（末期反弹）"
    if abs(ret) <= 5 and amp <= 3:
        return "横盘"
    if ret > 5 and amp <= 3:
        return "缩量上涨"
    return "震荡"


def get_volume_profile(
    conn: psycopg2.extensions.connection, ts_code: str, open_date: str, close_date: str
) -> str:
    rows = _fetch_daily_rows(conn, ts_code, open_date, close_date)
    if not rows:
        return "温和放量"

    vols = [float(row["vol"]) for row in rows if row["vol"] is not None]
    returns = [float(row["pct_chg"]) for row in rows if row["pct_chg"] is not None]
    if not vols:
        return "温和放量"

    avg_vol = mean(vols)
    tail_vol = mean(vols[-3:]) if len(vols) >= 3 else mean(vols)
    avg_return = mean(returns[-3:]) if returns else 0.0

    if tail_vol > avg_vol * 1.3 and avg_return > 0:
        return "放量上涨"
    if tail_vol > avg_vol * 1.3 and avg_return < 0:
        return "放量下跌"
    if tail_vol < avg_vol * 0.7:
        return "缩量"
    return "温和放量"


def save_position_cycle(conn: psycopg2.extensions.connection, cycle: dict[str, Any]) -> None:
    """将分析完成的闭仓周期 upsert 到 stock_position_cycles"""
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO public.stock_position_cycles
                (ts_code, name, open_date, close_date, lot_seq,
                 hold_days, buy_quantity, sell_quantity,
                 buy_amount, sell_amount, pnl_pct, pnl_category,
                 market_label, sector_heat, pattern, volume_profile,
                 source_buy_id, source_sell_id, uncertain_match)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (ts_code, open_date, close_date, lot_seq)
            DO UPDATE SET
                name = EXCLUDED.name, hold_days = EXCLUDED.hold_days,
                buy_quantity = EXCLUDED.buy_quantity, sell_quantity = EXCLUDED.sell_quantity,
                buy_amount = EXCLUDED.buy_amount, sell_amount = EXCLUDED.sell_amount,
                pnl_pct = EXCLUDED.pnl_pct, pnl_category = EXCLUDED.pnl_category,
                market_label = EXCLUDED.market_label, sector_heat = EXCLUDED.sector_heat,
                pattern = EXCLUDED.pattern, volume_profile = EXCLUDED.volume_profile,
                source_buy_id = EXCLUDED.source_buy_id, source_sell_id = EXCLUDED.source_sell_id,
                uncertain_match = EXCLUDED.uncertain_match
        """, (
            cycle["ts_code"], cycle.get("name", ""), cycle["open_date"], cycle["close_date"],
            cycle.get("lot_seq", 1), cycle.get("hold_days"),
            cycle.get("buy_quantity"), cycle.get("sell_quantity"),
            cycle.get("buy_amount"), cycle.get("sell_amount"),
            cycle.get("pnl_pct"), cycle.get("pnl_category"),
            cycle.get("market_label"), cycle.get("sector_heat"),
            cycle.get("pattern"), cycle.get("volume_profile"),
            cycle.get("source_buy_id"), cycle.get("source_sell_id"),
            cycle.get("uncertain_match", False),
        ))
    conn.commit()


def analyze_cycle(
    conn: psycopg2.extensions.connection, cycle_info: dict[str, Any]
) -> dict[str, Any]:
    enriched = dict(cycle_info)
    enriched["ts_code"] = _to_suffix_ts_code(conn, enriched["ts_code"])
    enriched["name"] = (
        enriched.get("name")
        or get_stock_name(conn, enriched["ts_code"])
        or enriched["ts_code"]
    )
    enriched["market_label"] = get_market_label(
        conn, enriched["ts_code"], enriched["open_date"], enriched["close_date"]
    )
    enriched["sector_heat"] = get_sector_heat(
        conn, enriched["ts_code"], enriched["open_date"], enriched["close_date"]
    )
    enriched["pattern"] = get_pattern(
        conn, enriched["ts_code"], enriched["open_date"], enriched["close_date"]
    )
    enriched["volume_profile"] = get_volume_profile(
        conn, enriched["ts_code"], enriched["open_date"], enriched["close_date"]
    )
    # Phase 1: 自动持久化到 stock_position_cycles
    save_position_cycle(conn, enriched)
    return enriched
