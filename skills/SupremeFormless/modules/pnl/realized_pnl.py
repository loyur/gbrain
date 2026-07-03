from __future__ import annotations

import re
import uuid
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from psycopg.rows import dict_row

from skills.SupremeFormless.portfolio.cash_balance import (
    _money,
    normalize_fund_source,
    read_cash_breakdown,
    write_cash_breakdown,
)


def _first_column(row: Any) -> Any:
    if row is None:
        return None
    if isinstance(row, dict):
        return next(iter(row.values()), None)
    return row[0]


def ensure_schema(conn, commit: bool = True) -> None:
    """Create required attribution tables if missing."""
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.portfolio_capital_events (
                event_time TIMESTAMP DEFAULT now(),
                account_name TEXT,
                note TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.pending_carry (
                id SERIAL PRIMARY KEY,
                ts_code TEXT NOT NULL,
                name TEXT,
                carry_shares INT NOT NULL,
                carry_amount NUMERIC(14,2) NOT NULL,
                status TEXT DEFAULT 'pending',
                source_trade_id TEXT,
                sell_trade_time TIMESTAMP,
                created_at TIMESTAMP DEFAULT now(),
                cleared_at TIMESTAMP
            )
            """
        )
        cur.execute(
            """
            ALTER TABLE public.pending_carry
                ADD COLUMN IF NOT EXISTS source_trade_id TEXT,
                ADD COLUMN IF NOT EXISTS sell_trade_time TIMESTAMP;
            """
        )
        # Add idempotency_key to stock_trades if missing (safe to re-run)
        cur.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'stock_trades'
                      AND column_name = 'idempotency_key'
                ) THEN
                    ALTER TABLE public.stock_trades ADD COLUMN idempotency_key TEXT;
                END IF;
            END $$;
        """)
        # Create unique index independently (non-partial, so ON CONFLICT works)
        cur.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_stock_trades_idempotency_key
                ON public.stock_trades (idempotency_key);
        """)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.stock_operation_log (
                id SERIAL PRIMARY KEY,
                ts_code TEXT NOT NULL,
                name TEXT,
                operation_type TEXT NOT NULL,
                shares INT NOT NULL,
                price NUMERIC(14,4) NOT NULL,
                trade_time TIMESTAMP NOT NULL,
                notes TEXT,
                shares_before INT,
                shares_after INT,
                cost_before NUMERIC(14,4),
                cost_after NUMERIC(14,4),
                net_proceeds NUMERIC(14,2),
                trade_fee NUMERIC(14,2),
                realized_pnl NUMERIC(14,2),
                is_intraday_t BOOLEAN DEFAULT false,
                source_trade_id TEXT,
                created_at TIMESTAMP DEFAULT now()
            )
            """
        )
        cur.execute(
            """
            ALTER TABLE public.stock_operation_log
                ADD COLUMN IF NOT EXISTS shares_before INT,
                ADD COLUMN IF NOT EXISTS shares_after INT,
                ADD COLUMN IF NOT EXISTS cost_before NUMERIC(14,4),
                ADD COLUMN IF NOT EXISTS cost_after NUMERIC(14,4),
                ADD COLUMN IF NOT EXISTS net_proceeds NUMERIC(14,2),
                ADD COLUMN IF NOT EXISTS trade_fee NUMERIC(14,2),
                ADD COLUMN IF NOT EXISTS realized_pnl NUMERIC(14,2),
                ADD COLUMN IF NOT EXISTS is_intraday_t BOOLEAN DEFAULT false,
                ADD COLUMN IF NOT EXISTS source_trade_id TEXT;
            """
        )
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_stock_op_log_idempotency
                ON public.stock_operation_log (ts_code, operation_type, trade_time);
            """
        )
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_stock_op_log_source_trade_idempotency
                ON public.stock_operation_log (source_trade_id, operation_type, trade_time)
                WHERE source_trade_id IS NOT NULL;
            """
        )
        cur.execute(
            """
            DO $$ BEGIN
                ALTER TABLE public.stock_operation_log ALTER COLUMN source_trade_id TYPE TEXT;
            EXCEPTION WHEN others THEN NULL;
            END $$;
            """
        )
        cur.execute(
            """
            UPDATE public.stock_operation_log o
            SET source_trade_id = t.idempotency_key
            FROM (
                SELECT st.idempotency_key, st.ts_code, st.trade_type, st.trade_date
                FROM public.stock_trades st
            ) t
            WHERE t.ts_code = o.ts_code
              AND t.trade_type = CASE o.operation_type WHEN 'buy' THEN '买入' WHEN 'sell' THEN '卖出' ELSE o.operation_type END
              AND t.trade_date = o.trade_time
              AND o.source_trade_id IS NULL;
            """
        )
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.portfolio_holding')")
        portfolio_holding_exists = bool(_first_column(cur.fetchone()))
    if portfolio_holding_exists:
        _ensure_holding_lifecycle_columns(conn)
    _ensure_holding_history_table(conn)
    if commit:
        conn.commit()


def _extract_amount_from_note(note: Any) -> float:
    text = str(note or "")
    match = re.search(r"amount=([+-]?\d+(?:\.\d+)?)", text)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            return 0.0

    match = re.search(r"pnl=([+-]?\d+(?:\.\d+)?)", text)
    if match:
        try:
            return abs(float(match.group(1)))
        except ValueError:
            return 0.0

    return 0.0



def _extract_shares_from_note(note: Any) -> int:
    """Extract shares from a portfolio_capital_events note string like
    'ts_code=300723.SZ;name=一品红;shares=39400;price=35.8390;pnl=-24591.08;amount=24591.08'"""
    text = str(note or "")
    match = re.search(r"shares=(\d+)", text)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return 0
    return 0


def _extract_price_from_note(note: Any) -> float | None:
    text = str(note or "")
    match = re.search(r"price=([+-]?\d+(?:\.\d+)?)", text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def fetch_today_realized_rows(conn, target_date: date) -> list[dict]:
    """Fetch realized PnL rows for ``target_date`` from capital events."""
    ensure_schema(conn, commit=False)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                event_time,
                account_name,
                note
            FROM public.portfolio_capital_events
            WHERE DATE(event_time) = %s
              AND account_name IN ('realized_profit', 'realized_loss')
              AND (note IS NULL OR note NOT LIKE '%%consumed=true%%')
            ORDER BY event_time DESC
            """,
            (target_date,),
        )
        rows = [dict(row) for row in cur.fetchall()]

    result: list[dict[str, Any]] = []
    for row in rows:
        amount = _extract_amount_from_note(row.get('note'))
        result.append(
            {
                'ts_code': None,
                'name': row.get('account_name') or 'UNKNOWN',
                'quantity': None,
                'price': None,
                'amount': amount,
                'carry_pending': False,
                'carry_only': False,
                'carry_shares': None,
                'carry_amount': None,
                'description': row.get('note'),
                'event_type': row.get('account_name'),
                'event_date': row.get('event_time').date() if row.get('event_time') else None,
                'created_at': row.get('event_time'),
            }
        )
    return result


def fetch_pending_carry_rows(conn) -> list[dict]:
    """Fetch pending carry rows from dedicated table or capital events fallback."""
    ensure_schema(conn, commit=False)

    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.pending_carry')")
        pending_carry_exists = bool(_first_column(cur.fetchone()))

    if pending_carry_exists:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    pc.ts_code,
                    COALESCE(pc.name, pc.ts_code, 'UNKNOWN') AS name,
                    pc.carry_shares,
                    pc.carry_amount,
                    pc.created_at AS carry_since,
                    COALESCE(ph.shares, 0) AS holding_shares,
                    COALESCE(ph.cost_price, 0) AS holding_cost_price
                FROM public.pending_carry pc
                LEFT JOIN LATERAL (
                    SELECT shares, cost_price
                    FROM public.portfolio_holding h
                    WHERE h.ts_code = pc.ts_code
                      AND COALESCE(h.status, 'active') = 'active'
                      AND COALESCE(h.shares, 0) > 0
                    ORDER BY h.buy_date DESC NULLS LAST, h.id DESC
                    LIMIT 1
                ) ph ON TRUE
                WHERE pc.status = 'pending'
                ORDER BY pc.created_at DESC, pc.id DESC
                """
            )
            rows = [dict(row) for row in cur.fetchall()]
            for row in rows:
                row['carry_shares'] = int(row.get('carry_shares') or 0)
                row['carry_amount'] = float(row.get('carry_amount') or 0.0)
                row['holding_shares'] = int(row.get('holding_shares') or 0)
                row['holding_cost_price'] = float(row.get('holding_cost_price') or 0.0)
            return rows

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                COALESCE(ce.account_name, 'UNKNOWN') AS name,
                ce.note,
                ce.event_time AS carry_since
            FROM public.portfolio_capital_events ce
            WHERE ce.account_name = 'pending_carry'
            ORDER BY ce.event_time DESC
            """
        )
        rows = [dict(row) for row in cur.fetchall()]
        for row in rows:
            row['ts_code'] = None
            row['carry_shares'] = 0
            row['carry_amount'] = _extract_amount_from_note(row.get('note'))
            row['holding_shares'] = 0
            row['holding_cost_price'] = 0.0
        return rows


def _insert_capital_event(conn, event_time: datetime, event_type: str, note: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.portfolio_capital_events
                (event_time, event_type, amount, account_name, note, affects_available_cash)
            VALUES (%s, %s, 0, %s, %s, false)
            """,
            (event_time, event_type, event_type, note),
        )



TRADE_FEE_RATE = Decimal("0.000135")  # 单向费率 ≈0.0135%，基于 stock_trades 全量重建后反算
STAMP_TAX_RATE = Decimal("0.0005")  # 卖出印花税率 0.05%，仅卖出时计入成本
T0_BUYBACK_DEADLINE = time(15, 0)
PENDING_CLOSE_STATUS = "pending_close"
PORTFOLIO_HOLDING_STATUS_CHECK = "portfolio_holding_status_check"
PORTFOLIO_HOLDING_TS_CODE_UNIQUE = "uq_portfolio_holding_ts_code"
PORTFOLIO_HOLDING_ACTIVE_TS_CODE_UNIQUE = "uq_portfolio_holding_active_ts_code"


def _is_before_t0_deadline(value: datetime) -> bool:
    """Check if trade time is before (or at) the T+0 buyback deadline.
    
    15:00 及之前触发的买入视为 T+0 买回（含收盘集合竞价兼容）。
    """
    return value.time() <= T0_BUYBACK_DEADLINE


def _ensure_holding_lifecycle_columns(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE public.portfolio_holding ADD COLUMN IF NOT EXISTS id BIGSERIAL")
        cur.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM pg_constraint
                    WHERE conrelid = 'public.portfolio_holding'::regclass
                      AND conname = 'portfolio_holding_pkey'
                      AND pg_get_constraintdef(oid) = 'PRIMARY KEY (ts_code)'
                ) THEN
                    ALTER TABLE public.portfolio_holding DROP CONSTRAINT portfolio_holding_pkey;
                END IF;

                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_constraint
                    WHERE conrelid = 'public.portfolio_holding'::regclass
                      AND contype = 'p'
                ) THEN
                    ALTER TABLE public.portfolio_holding ADD PRIMARY KEY (id);
                END IF;
            END $$;
            """
        )
        cur.execute(
            f"ALTER TABLE public.portfolio_holding DROP CONSTRAINT IF EXISTS {PORTFOLIO_HOLDING_TS_CODE_UNIQUE}"
        )
        cur.execute("ALTER TABLE public.portfolio_holding ADD COLUMN IF NOT EXISTS buy_date DATE")
        cur.execute("ALTER TABLE public.portfolio_holding ADD COLUMN IF NOT EXISTS sell_date DATE")
        cur.execute("ALTER TABLE public.portfolio_holding ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'active'")
        cur.execute("UPDATE public.portfolio_holding SET status = 'active' WHERE status IS NULL")
        cur.execute("ALTER TABLE public.portfolio_holding ALTER COLUMN status SET DEFAULT 'active'")
        cur.execute(
            f"""
            ALTER TABLE public.portfolio_holding
            DROP CONSTRAINT IF EXISTS {PORTFOLIO_HOLDING_STATUS_CHECK}
            """
        )
        cur.execute(
            f"""
            ALTER TABLE public.portfolio_holding
            ADD CONSTRAINT {PORTFOLIO_HOLDING_STATUS_CHECK}
            CHECK (status IN ('candidate', 'active', 'exiting', 'pending_close', 'closed', 'cancelled'))
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_portfolio_holding_ts_code_status_buy_date
                ON public.portfolio_holding (ts_code, status, buy_date DESC, id DESC)
            """
        )
        cur.execute(
            f"""
            CREATE UNIQUE INDEX IF NOT EXISTS {PORTFOLIO_HOLDING_ACTIVE_TS_CODE_UNIQUE}
                ON public.portfolio_holding (ts_code)
                WHERE status = 'active'
            """
        )


def _ensure_holding_history_table(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.portfolio_holding_history (
                id SERIAL PRIMARY KEY,
                ts_code TEXT NOT NULL,
                name TEXT,
                shares INT DEFAULT 0,
                cost_price NUMERIC(14,4) DEFAULT 0,
                current_price NUMERIC(14,4) DEFAULT 0,
                pnl NUMERIC(14,2) DEFAULT 0,
                pnl_pct NUMERIC(8,4) DEFAULT 0,
                buy_date DATE,
                sell_date DATE,
                status TEXT DEFAULT 'closed',
                peak_price NUMERIC(14,4),
                trailing_stop_price NUMERIC(14,4),
                source_trade_id TEXT,
                close_reason TEXT,
                closed_at TIMESTAMP DEFAULT now(),
                holding_update_time TIMESTAMP,
                created_at TIMESTAMP DEFAULT now()
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_portfolio_holding_history_ts_code_closed_at
                ON public.portfolio_holding_history (ts_code, closed_at DESC)
            """
        )
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_portfolio_holding_history_source_trade
                ON public.portfolio_holding_history (source_trade_id)
                WHERE source_trade_id IS NOT NULL
            """
        )


def _archive_closed_holding(
    conn,
    ts_code: str,
    *,
    close_reason: str,
    source_trade_id: str | None,
) -> None:
    _ensure_holding_history_table(conn)
    with conn.cursor() as cur:
        if source_trade_id:
            cur.execute(
                """
                INSERT INTO public.portfolio_holding_history (
                    ts_code, name, shares, cost_price, current_price, pnl, pnl_pct,
                    buy_date, sell_date, status, peak_price, trailing_stop_price,
                    source_trade_id, close_reason, closed_at, holding_update_time
                )
                SELECT
                    ts_code, name, shares, cost_price, current_price, pnl, pnl_pct,
                    buy_date, sell_date, status, peak_price, trailing_stop_price,
                    %s, %s, now(), update_time
                FROM public.portfolio_holding
                WHERE ts_code = %s
                  AND status = 'closed'
                ON CONFLICT (source_trade_id) WHERE source_trade_id IS NOT NULL DO NOTHING
                """,
                (source_trade_id, close_reason, ts_code),
            )
            return

        cur.execute(
            """
            INSERT INTO public.portfolio_holding_history (
                ts_code, name, shares, cost_price, current_price, pnl, pnl_pct,
                buy_date, sell_date, status, peak_price, trailing_stop_price,
                source_trade_id, close_reason, closed_at, holding_update_time
            )
            SELECT
                ts_code, name, shares, cost_price, current_price, pnl, pnl_pct,
                buy_date, sell_date, status, peak_price, trailing_stop_price,
                NULL, %s, now(), update_time
            FROM public.portfolio_holding ph
            WHERE ph.ts_code = %s
              AND ph.status = 'closed'
              AND NOT EXISTS (
                  SELECT 1
                  FROM public.portfolio_holding_history h
                  WHERE h.ts_code = ph.ts_code
                    AND h.sell_date IS NOT DISTINCT FROM ph.sell_date
                    AND h.close_reason = %s
              )
            """,
            (close_reason, ts_code, close_reason),
        )


def _insert_holding_history_record(
    conn,
    *,
    ts_code: str,
    name: str | None,
    shares: int,
    cost_price: Decimal,
    current_price: Decimal,
    pnl: Decimal,
    pnl_pct: Decimal,
    buy_date: date | None,
    sell_date: date | None,
    peak_price: Decimal | None,
    trailing_stop_price: Decimal | None,
    source_trade_id: str | None,
    close_reason: str,
    holding_update_time: datetime | None,
) -> None:
    _ensure_holding_history_table(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.portfolio_holding_history (
                ts_code, name, shares, cost_price, current_price, pnl, pnl_pct,
                buy_date, sell_date, status, peak_price, trailing_stop_price,
                source_trade_id, close_reason, closed_at, holding_update_time
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, 'closed', %s, %s,
                %s, %s, now(), %s
            )
            ON CONFLICT (source_trade_id) WHERE source_trade_id IS NOT NULL DO NOTHING
            """,
            (
                ts_code,
                name,
                shares,
                cost_price,
                current_price,
                pnl,
                pnl_pct,
                buy_date,
                sell_date,
                peak_price,
                trailing_stop_price,
                source_trade_id,
                close_reason,
                holding_update_time,
            ),
        )


def _calculate_t0_buyback_cost(
    buy_gross_amount: Decimal,
    buy_shares: int,
    matched_original_cost: Decimal,
    matched_sell_amount: Decimal,
    existing_total_cost: Decimal = Decimal("0"),
    fallback_carry_amount: Decimal = Decimal("0"),
) -> Decimal:
    """Return T+0 buyback cost by cash-flow cost basis, excluding fees."""
    if buy_shares <= 0:
        return Decimal("0")
    if matched_sell_amount != 0:
        deferred_cost = matched_original_cost - matched_sell_amount
    else:
        deferred_cost = -fallback_carry_amount
    adjusted_total = existing_total_cost + buy_gross_amount + deferred_cost
    return (adjusted_total / Decimal(str(buy_shares))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )


def _buyback_holding_status(has_residual_pending: bool) -> str:
    return "active"


def _should_reactivate_after_pending_finalize(holding_status: str, holding_shares: int) -> bool:
    return holding_status != PENDING_CLOSE_STATUS or holding_shares > 0


def _has_same_day_pending_carry(conn, ts_code: str, trade_time: datetime) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1
            FROM public.pending_carry
            WHERE ts_code=%s
              AND status='pending'
              AND carry_shares > 0
              AND DATE(COALESCE(sell_trade_time, created_at))=%s
            LIMIT 1
            """,
            (ts_code, trade_time.date()),
        )
        return _first_column(cur.fetchone()) is not None


def _mark_holding_after_buyback(
    conn,
    holding_id: int,
    ts_code: str,
    name: str,
    trade_time: datetime,
    *,
    has_residual_pending: bool,
) -> None:
    next_status = _buyback_holding_status(has_residual_pending)
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE public.portfolio_holding
            SET name = COALESCE(%s, name),
                status = %s,
                buy_date = COALESCE(buy_date, %s),
                sell_date = CASE WHEN %s = 'pending_close' THEN COALESCE(sell_date, %s) ELSE NULL END,
                update_time = now()
            WHERE id = %s
            """,
            (name, next_status, trade_time.date(), next_status, trade_time.date(), holding_id),
        )


def _book_realized_event(
    conn,
    event_time: datetime,
    ts_code: str,
    name: str,
    shares: int,
    price: Decimal,
    pnl: float,
    *,
    pending_close: bool = False,
) -> None:
    event_type = 'realized_profit' if pnl >= 0 else 'realized_loss'
    suffix = ";pending_close=true" if pending_close else ""
    event_note = (
        f"ts_code={ts_code};name={name};shares={shares};price={float(price):.4f};"
        f"pnl={pnl:.2f};amount={abs(pnl):.2f}{suffix}"
    )
    _insert_capital_event(conn, event_time, event_type, event_note)


def finalize_pending_closes(conn, as_of: datetime | None = None, commit: bool = False) -> dict[str, Any]:
    """Confirm pending-close positions after the 15:00 same-day buyback window.

    A full sell before 15:00 is only provisional. After 15:00, any residual
    pending carry becomes realized. If the holding is still pending_close it is
    closed; if a partial buyback already reopened it, the active row is kept.
    """
    if as_of is None:
        as_of = datetime.now()

    ensure_schema(conn, commit=False)
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.portfolio_holding')")
        if not _first_column(cur.fetchone()):
            return {'finalized': 0, 'as_of': as_of}

    finalized = 0
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                pc.id,
                pc.ts_code,
                COALESCE(pc.name, ph.name, pc.ts_code) AS name,
                pc.carry_shares,
                pc.carry_amount,
                COALESCE(pc.sell_trade_time, pc.created_at) AS sell_trade_time,
                pc.source_trade_id,
                COALESCE(sol.price, 0) AS sell_price,
                COALESCE(sol.cost_before, 0) AS cost_before,
                ph.id AS holding_id,
                ph.buy_date,
                COALESCE(ph.shares, 0) AS holding_shares,
                ph.peak_price,
                ph.trailing_stop_price,
                ph.update_time AS holding_update_time,
                COALESCE(ph.status, '') AS holding_status
            FROM public.pending_carry pc
            LEFT JOIN LATERAL (
                SELECT *
                FROM public.portfolio_holding h
                WHERE h.ts_code = pc.ts_code
                  AND h.status = 'pending_close'
                  AND COALESCE(h.shares, 0) = 0
                ORDER BY h.sell_date DESC NULLS LAST, h.update_time DESC NULLS LAST, h.id DESC
                LIMIT 1
            ) ph ON TRUE
            LEFT JOIN public.stock_operation_log sol
              ON sol.source_trade_id = pc.source_trade_id
            WHERE pc.status = 'pending'
              AND DATE(COALESCE(pc.sell_trade_time, pc.created_at)) <= %s
            ORDER BY COALESCE(pc.sell_trade_time, pc.created_at) ASC, pc.id ASC
            FOR UPDATE OF pc
            """,
            (as_of.date(),),
        )
        rows = [dict(row) for row in cur.fetchall()]

    for row in rows:
        sell_trade_time = row.get('sell_trade_time') or as_of
        if sell_trade_time.date() == as_of.date() and _is_before_t0_deadline(as_of):
            continue

        pnl = float(row.get('carry_amount') or 0.0)
        shares = int(row.get('carry_shares') or 0)
        cost_before = Decimal(str(row.get('cost_before') or 0))
        sell_price = Decimal(str(row.get('sell_price') or 0))
        holding_status = str(row.get('holding_status') or '')
        holding_shares = int(row.get('holding_shares') or 0)
        _book_realized_event(
            conn,
            sell_trade_time,
            str(row['ts_code']),
            str(row.get('name') or row['ts_code']),
            shares,
            sell_price,
            pnl,
            pending_close=True,
        )
        _insert_holding_history_record(
            conn,
            ts_code=str(row['ts_code']),
            name=str(row.get('name') or row['ts_code']),
            shares=shares,
            cost_price=cost_before,
            current_price=sell_price,
            pnl=Decimal(str(pnl)),
            pnl_pct=Decimal("0"),
            buy_date=row.get('buy_date'),
            sell_date=sell_trade_time.date(),
            peak_price=Decimal(str(row['peak_price'])) if row.get('peak_price') is not None else None,
            trailing_stop_price=(
                Decimal(str(row['trailing_stop_price']))
                if row.get('trailing_stop_price') is not None
                else None
            ),
            source_trade_id=row.get('source_trade_id'),
            close_reason='pending_close_finalized',
            holding_update_time=row.get('holding_update_time'),
        )
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE public.pending_carry
                SET status='settled', cleared_at=now()
                WHERE id=%s
                """,
                (row['id'],),
            )
            cur.execute(
                """
                UPDATE public.portfolio_holding
                SET shares=0,
                    cost_price=0,
                    pnl=0,
                    pnl_pct=0,
                    status='closed',
                    sell_date=%s,
                    update_time=now()
                WHERE id=%s
                  AND status='pending_close'
                  AND COALESCE(shares, 0)=0
                """,
                (sell_trade_time.date(), row.get('holding_id')),
            )
            if row.get('source_trade_id'):
                cur.execute(
                    """
                    UPDATE public.stock_operation_log
                    SET realized_pnl=%s, is_intraday_t=false
                    WHERE source_trade_id=%s
                      AND operation_type='sell'
                    """,
                    (pnl, row['source_trade_id']),
                )
            if _should_reactivate_after_pending_finalize(holding_status, holding_shares):
                cur.execute(
                    """
                    UPDATE public.portfolio_holding
                    SET sell_date=NULL,
                        status='active',
                        update_time=now()
                    WHERE ts_code=%s
                      AND COALESCE(status, 'active') = 'active'
                      AND shares > 0
                    """,
                    (row['ts_code'],),
                )
        finalized += 1

    # ── Clean up stale historical pending_close records ──
    # These are holdings that were marked pending_close on a prior day but
    # never reached the main loop above (e.g. missed finalize runs).  Their
    # realized_pnl was already recorded in capital_events, so we only need
    # to flip status → 'closed'.
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE public.portfolio_holding
            SET status='closed',
                shares=0,
                cost_price=0,
                pnl=0,
                pnl_pct=0,
                update_time=now()
            WHERE status='pending_close'
              AND sell_date < %s
            """,
            (as_of.date(),),
        )
        stale_closed = cur.rowcount
        if stale_closed:
            finalized += stale_closed

    if commit:
        conn.commit()
    return {'finalized': finalized, 'as_of': as_of}


def _compute_total_holdings_market_value(conn) -> Decimal:
    """Lightweight query: sum of shares * cost_price for all active holdings."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COALESCE(SUM(COALESCE(shares, 0) * COALESCE(cost_price, 0)), 0)
            FROM public.portfolio_holding
            WHERE COALESCE(status, 'active') = 'active'
              AND COALESCE(shares, 0) > 0
            """
        )
        row = cur.fetchone()
        return _money(row[0] if row else 0)


def record_trade(
    conn,
    ts_code: str,
    name: str,
    action: str,
    shares: int,
    price: float,
    trade_time: datetime | None = None,
    force_clear: bool = False,
    source_trade_id: str | None = None,
    fund_source: str = "auto",
) -> dict:
    """Execute a buy/sell trade with full carry state machine.

    This is the core function called by scripts/record_trade.py.
    It handles: stock_trades write, operation_log write, cash update,
    holding update, carry generation/consumption, and realized PnL booking.
    """
    if source_trade_id is None:
        source_trade_id = str(uuid.uuid4())
    if trade_time is None:
        trade_time = datetime.now()
    fund_source = normalize_fund_source(fund_source)

    price_d = Decimal(str(price))
    fee = (Decimal(str(shares)) * price_d * TRADE_FEE_RATE).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    # --- Ensure tables exist ---
    ensure_schema(conn, commit=False)
    finalize_pending_closes(conn, as_of=trade_time, commit=False)
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.portfolio_holding')")
        if not _first_column(cur.fetchone()):
            cur.execute("""
                CREATE TABLE IF NOT EXISTS public.portfolio_holding (
                    id BIGSERIAL PRIMARY KEY,
                    ts_code TEXT NOT NULL, name TEXT, shares INT DEFAULT 0,
                    cost_price NUMERIC(14,4) DEFAULT 0, current_price NUMERIC(14,4) DEFAULT 0,
                    pnl NUMERIC(14,2) DEFAULT 0, pnl_pct NUMERIC(8,4) DEFAULT 0,
                    update_time TIMESTAMP DEFAULT now(), peak_price NUMERIC(14,4),
                    trailing_stop_price NUMERIC(14,4)
                )
            """)
            _ensure_holding_lifecycle_columns(conn)
        cur.execute("SELECT to_regclass('public.portfolio_cash_balance')")
        if not _first_column(cur.fetchone()):
            cur.execute("""
                CREATE TABLE IF NOT EXISTS public.portfolio_cash_balance (
                    ts_code TEXT PRIMARY KEY DEFAULT 'FUND_CASH',
                    cash_amount NUMERIC(14,2) DEFAULT 0, update_time TIMESTAMP DEFAULT now()
                )
            """)

    # --- Read current cash ---
    cash_before_breakdown = read_cash_breakdown(conn, for_update=True, ensure_rows=True)
    own_cash_before = cash_before_breakdown.own_cash
    margin_used_before = cash_before_breakdown.margin_used
    cash_before = float(cash_before_breakdown.net_cash)
    own_cash_after = own_cash_before
    margin_used_after = margin_used_before
    margin_delta = Decimal("0.00")
    margin_repaid = Decimal("0.00")

    # --- Read current holding ---
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT *
            FROM public.portfolio_holding
            WHERE ts_code = %s
              AND COALESCE(status, 'active') = 'active'
              AND COALESCE(shares, 0) > 0
            ORDER BY buy_date DESC NULLS LAST, id DESC
            LIMIT 1
            FOR UPDATE
            """,
            (ts_code,),
        )
        row = cur.fetchone()
        holding = dict(row) if row else None
        holding_id = int(holding['id']) if holding and holding.get('id') is not None else None

    realized_pnl = None
    fully_cleared = False
    carry_generated = False
    carry_amount_val = None
    carry_shares_val = None
    carry_consumed = False
    is_pending_close = False

    if action == 'buy':
        gross_buy_amount = Decimal(str(shares)) * price_d
        net_cost = (gross_buy_amount + fee).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        buy_trade_type = "融资买入" if fund_source == "margin" else "买入"
        if fund_source == "margin":
            margin_delta = net_cost
        elif fund_source == "self":
            self_paid = min(max(own_cash_before, Decimal("0.00")), net_cost)
            margin_delta = net_cost - self_paid
            own_cash_after = own_cash_before - self_paid
        else:
            self_paid = min(max(own_cash_before, Decimal("0.00")), net_cost)
            margin_delta = net_cost - self_paid
            own_cash_after = own_cash_before - self_paid
        margin_used_after = margin_used_before + margin_delta
        total_assets_after = _compute_total_holdings_market_value(conn)
        total_assets_val = own_cash_after + total_assets_after
        cash_after = float((total_assets_val - margin_used_after).quantize(Decimal("0.01")))
        old_shares = int(holding.get('shares', 0)) if holding else 0
        old_cost = Decimal(str(holding.get('cost_price', 0))) if holding else Decimal("0")
        new_shares_after = old_shares + shares
        if new_shares_after > 0:
            new_total_cost = old_cost * Decimal(str(old_shares)) + gross_buy_amount
            new_avg_cost = (new_total_cost / Decimal(str(new_shares_after))).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
        else:
            new_avg_cost = Decimal("0")

        # Write trade
        code_val = ts_code.split('.')[0] if '.' in ts_code else ts_code
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO public.stock_trades
                    (code, ts_code, name, trade_type, quantity, price, trade_date, notes, idempotency_key)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (idempotency_key) DO NOTHING
            """, (
                code_val,
                ts_code,
                name,
                buy_trade_type,
                shares,
                price_d,
                trade_time,
                f"fund_source={fund_source};margin_delta={float(margin_delta):.2f}",
                source_trade_id,
            ))
            cur.execute("""
                INSERT INTO public.stock_operation_log
                    (ts_code, name, operation_type, shares, price, trade_time, notes,
                     shares_before, shares_after, cost_before, cost_after,
                     net_proceeds, trade_fee,
                     realized_pnl, is_intraday_t, source_trade_id)
                VALUES (%s,%s,'buy',%s,%s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,
                        NULL, false, %s)
                ON CONFLICT (source_trade_id, operation_type, trade_time)
                    WHERE source_trade_id IS NOT NULL DO NOTHING
                RETURNING id
            """, (
                ts_code,
                name,
                shares,
                float(price_d),
                trade_time,
                f"fund_source={fund_source};margin_delta={float(margin_delta):.2f}",
                old_shares,
                new_shares_after,
                float(old_cost),
                float(new_avg_cost),
                -(float(net_cost)),
                float(fee),
                source_trade_id,
            ))
            inserted = cur.fetchone()
            if inserted is None:
                conn.rollback()
                print(f"操作日志已存在 (ts_code={ts_code}, operation_type=buy, trade_time={trade_time})，持仓变更已中止")
                return {
                    'error': 'duplicate_operation_log',
                    'action': 'buy',
                    'ts_code': ts_code,
                    'message': '操作日志已存在，持仓变更已中止以避免数据不一致',
                }

        # Update holding cost basis using成交价加权平均，不把手续费并入持仓成本。
        if holding and holding.get('shares', 0) > 0:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE public.portfolio_holding
                    SET shares=%s,
                        cost_price=%s,
                        current_price=%s,
                        status='active',
                        sell_date=NULL,
                        update_time=now()
                    WHERE id=%s
                """, (new_shares_after, new_avg_cost, price_d, holding_id))
        else:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO public.portfolio_holding
                        (ts_code, name, shares, cost_price, current_price, peak_price, buy_date, sell_date, status, update_time)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,NULL,'active',now())
                    RETURNING id
                """, (ts_code, name, shares, new_avg_cost, price_d, price_d, trade_time.date()))
                inserted_holding = cur.fetchone()
                holding_id = int(inserted_holding[0]) if inserted_holding else None

        # Consume pending carry if same-day buyback before 15:00
        if _is_before_t0_deadline(trade_time):
            # First, gather pending carry from dedicated table
            # When old_shares==0 (full-clear buyback), load ALL pending carries
            # regardless of date — the new position must inherit the cumulative
            # floating PnL, not just today's sell batch carry.
            # When old_shares>0 (partial buyback), only same-day carries apply.
            # Two hardcoded queries (no f-string SQL) to avoid injection risk.
            if old_shares == 0:
                pending_query = """
                    SELECT
                        pc.id,
                        pc.carry_shares,
                        pc.carry_amount,
                        sol.shares_before AS sell_shares_before,
                        sol.cost_before AS sell_cost_before,
                        sol.price AS sell_price,
                        sol.net_proceeds AS sell_net_proceeds,
                        sol.shares AS original_carry_shares
                    FROM public.pending_carry pc
                    LEFT JOIN public.stock_operation_log sol
                      ON sol.source_trade_id = pc.source_trade_id
                    WHERE pc.ts_code=%s
                      AND pc.status='pending'
                    ORDER BY COALESCE(pc.sell_trade_time, pc.created_at) ASC, pc.id ASC
                    FOR UPDATE OF pc
                """
                pending_params: list[Any] = [ts_code]
            else:
                pending_query = """
                    SELECT
                        pc.id,
                        pc.carry_shares,
                        pc.carry_amount,
                        sol.shares_before AS sell_shares_before,
                        sol.cost_before AS sell_cost_before,
                        sol.price AS sell_price,
                        sol.net_proceeds AS sell_net_proceeds,
                        sol.shares AS original_carry_shares
                    FROM public.pending_carry pc
                    LEFT JOIN public.stock_operation_log sol
                      ON sol.source_trade_id = pc.source_trade_id
                    WHERE pc.ts_code=%s
                      AND pc.status='pending'
                      AND DATE(COALESCE(pc.sell_trade_time, pc.created_at))=%s
                    ORDER BY COALESCE(pc.sell_trade_time, pc.created_at) ASC, pc.id ASC
                    FOR UPDATE OF pc
                """
                pending_params = [ts_code, trade_time.date()]
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(pending_query, pending_params)
                pending_rows = [dict(r) for r in cur.fetchall()]

            # Also check portfolio_capital_events for same-day realized carry on same ts_code.
            # This handles the fully_cleared sell case where pending_carry was never created
            # but realized_profit / realized_loss was written to capital_events.
            # ⚠️ Only query when pending_rows is empty to avoid double consumption:
            #    when pending_carry table already has records, those already represent
            #    all the realized carry for today's buyback, and appending capital_events
            #    again would duplicate the carry.
            carry_rows = []
            if not pending_rows:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute("""
                        SELECT id, account_name, note, event_time FROM public.portfolio_capital_events
                        WHERE account_name IN ('realized_profit', 'realized_loss')
                          AND DATE(event_time) = %s
                          AND note LIKE %s
                          AND note NOT LIKE %s
                        ORDER BY event_time ASC
                        FOR UPDATE
                    """, (trade_time.date(), f'%ts_code={ts_code};%', r'%consumed=true%'))
                    carry_rows = [dict(r) for r in cur.fetchall()]

            # Augment pending_rows with realized carry entries from capital_events.
            for cr in carry_rows:
                carry_note = cr['note']
                carry_shares = _extract_shares_from_note(carry_note)
                carry_amount = _extract_amount_from_note(carry_note)
                if cr['account_name'] == 'realized_loss':
                    carry_amount = -abs(carry_amount)
                else:
                    carry_amount = abs(carry_amount)
                pending_rows.append({
                    'id': -cr['id'],  # negative = synthetic, from capital_events
                    'carry_shares': carry_shares,
                    'carry_amount': carry_amount,
                    'from_events': True,
                    '_ce_id': cr['id'],  # actual capital_events PK for consumed-marker update
                    '_note': cr['note'],  # original note for consumed-marker append
                    'sell_price': _extract_price_from_note(cr['note']),
                })

            remaining = shares
            total_carry_consumed = 0.0
            total_shares_consumed = 0
            matched_original_cost = Decimal("0")
            matched_sell_amount = Decimal("0")
            for pr in pending_rows:
                if remaining <= 0:
                    break
                # Same-day fully-cleared + buyback (old_shares==0 from capital_events):
                # inherit full carry amount, not ratio-based.
                # Bound match_s by remaining to avoid over-consuming carry when
                # buy_shares < sell_shares.
                is_buyback_from_clear = (old_shares == 0 and pr.get('from_events'))
                if is_buyback_from_clear:
                    match_s = min(remaining, pr['carry_shares'])
                    ratio = match_s / pr['carry_shares'] if pr['carry_shares'] > 0 else 0
                    match_a = float(pr['carry_amount']) * ratio
                else:
                    match_s = min(remaining, pr['carry_shares'])
                    ratio = match_s / pr['carry_shares'] if pr['carry_shares'] > 0 else 0
                    match_a = float(pr['carry_amount']) * ratio
                total_carry_consumed += match_a
                total_shares_consumed += match_s
                sell_cost_before = pr.get('sell_cost_before')
                sell_price = pr.get('sell_price')
                sell_net_proceeds = pr.get('sell_net_proceeds')
                if sell_cost_before is not None and sell_price is not None:
                    # 跨日 carry（old_shares > 0）：用当前持仓成本替代历史 sell_cost_before
                    if old_shares > 0:
                        effective_cost = float(old_cost)
                        sell_cost_before = effective_cost
                    matched_original_cost += Decimal(str(sell_cost_before)) * Decimal(str(match_s))
                    # Use net proceeds (after fees+tax) pro-rated by original sell shares.
                    # pr['original_carry_shares'] is the sell op_log's shares column (original sell quantity),
                    # which does NOT get decremented on partial consumption.
                    if sell_net_proceeds is not None:
                        orig_ratio = match_s / pr['original_carry_shares'] if pr['original_carry_shares'] > 0 else 0
                        matched_sell_amount += Decimal(str(sell_net_proceeds)) * Decimal(str(orig_ratio))
                    else:
                        matched_sell_amount += Decimal(str(sell_price)) * Decimal(str(match_s))
                elif pr.get('from_events') and sell_price is not None:
                    matched_sell = Decimal(str(sell_price)) * Decimal(str(match_s))
                    matched_sell_amount += matched_sell
                    matched_original_cost += matched_sell - Decimal(str(match_a))
                remaining -= match_s
                if match_s >= pr['carry_shares']:
                    if pr.get('from_events'):
                        # Mark capital_events as consumed to prevent re-use by later buys.
                        consumed_note = pr.get('_note') or ''
                        if consumed_note and 'consumed=true' not in consumed_note:
                            consumed_note = consumed_note + ';consumed=true'
                            with conn.cursor() as cur:
                                cur.execute(
                                    "UPDATE public.portfolio_capital_events SET note=%s WHERE id=%s",
                                    (consumed_note, pr['_ce_id']),
                                )
                    else:
                        with conn.cursor() as cur:
                            cur.execute("UPDATE public.pending_carry SET status='cleared', cleared_at=now() WHERE id=%s", (pr['id'],))
                else:
                    if not pr.get('from_events'):
                        with conn.cursor() as cur:
                            cur.execute("UPDATE public.pending_carry SET carry_shares=carry_shares-%s, carry_amount=%s WHERE id=%s",
                                       (match_s, float(pr['carry_amount']) - match_a, pr['id']))
            carry_consumed = remaining < shares

            # Same-day buyback keeps the sold leg's deferred PnL in the
            # continuing position instead of resetting cost to the buy price.
            # Source-aware T+0 formula (2026-06-23 Zhuque fix):
            #   - full-clear (old_shares == 0): always use T+0 formula
            #   - partial sell+buyback (old_shares > 0): use T+0 formula when
            #     matched_original_cost > 0, because the sell-side carry has
            #     cost info whose deferred_cost (matched_original_cost -
            #     matched_sell_amount) would be lost by weighted average.
            #   - weighted average fast-path retained only for: no carry
            #     consumption, or carry without cost info (matched_original_cost==0).
            #   Cases covered: full-clear, pending-close, from_events, and
            #   unabsorbed carry buybacks all route to T+0 formula.
            if carry_consumed and (old_shares == 0 or matched_original_cost > 0):
                buyback_cost = _calculate_t0_buyback_cost(
                    gross_buy_amount,
                    new_shares_after,
                    matched_original_cost,
                    matched_sell_amount,
                    existing_total_cost=old_cost * Decimal(str(old_shares)),
                    fallback_carry_amount=Decimal(str(total_carry_consumed)),
                )
            elif carry_consumed and old_shares > 0 and matched_original_cost == 0:
                # old_shares>0 with matched_original_cost==0 means LEFT JOIN on
                # pending_carry.sell_cost_before failed (NULL), so main-path
                # deferred_cost = 0.  Fallback_carry_amount still carries the
                # correct PnL info, so use T+0 formula with fallback instead
                # of plain weighted average (which would lose deferred cost).
                buyback_cost = _calculate_t0_buyback_cost(
                    gross_buy_amount,
                    new_shares_after,
                    Decimal("0"),
                    Decimal("0"),
                    existing_total_cost=old_cost * Decimal(str(old_shares)),
                    fallback_carry_amount=Decimal(str(total_carry_consumed)),
                )
            elif carry_consumed and old_shares > 0:
                buyback_cost = (
                    (old_cost * Decimal(str(old_shares)) + gross_buy_amount)
                    / Decimal(str(new_shares_after))
                ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            else:
                buyback_cost = None
            # Only proceed with holding cost update when buyback_cost was set
            # (carry_consumed case handled above; no-carry buy still uses
            #  new_avg_cost from the earlier buy-avg calculation at line ~950)
            if buyback_cost is not None:
                # Update holding cost
                with conn.cursor() as cur:
                    cur.execute("""
                        UPDATE public.portfolio_holding
                        SET cost_price=%s, update_time=now()
                        WHERE id=%s
                    """, (float(buyback_cost), holding_id))
                # Update operation_log cost_after to reflect carry-adjusted cost
                with conn.cursor() as cur:
                    cur.execute("""
                        UPDATE public.stock_operation_log
                        SET cost_after=%s
                        WHERE ts_code=%s AND operation_type='buy' AND trade_time=%s
                    """, (float(buyback_cost), ts_code, trade_time))
                # Store adjusted cost for caller's return value consistency
                new_avg_cost = buyback_cost
            if carry_consumed and old_shares == 0:
                _mark_holding_after_buyback(
                    conn,
                    holding_id,
                    ts_code,
                    name,
                    trade_time,
                    has_residual_pending=_has_same_day_pending_carry(conn, ts_code, trade_time),
                )

    elif action == 'sell':
        if not holding:
            return {'error': 'no_holding', 'action': 'sell', 'ts_code': ts_code}

        available = holding.get('shares', 0)
        sell_shares = available if force_clear else min(shares, available)
        old_shares = int(holding.get('shares', 0) or 0)
        old_cost_price = Decimal(str(holding.get('cost_price', 0) or 0))
        shares_before = old_shares
        remaining_shares = old_shares - sell_shares
        stamp_tax = (Decimal(str(sell_shares)) * price_d * STAMP_TAX_RATE).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        sell_cost = fee + stamp_tax
        net_proceeds = (
            Decimal(str(sell_shares)) * price_d - sell_cost
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if fund_source in {"auto", "margin"}:
            margin_repaid = min(margin_used_before, net_proceeds)
        own_cash_after = own_cash_before + (net_proceeds - margin_repaid)
        margin_used_after = margin_used_before - margin_repaid
        total_assets_after = _compute_total_holdings_market_value(conn)
        total_assets_val = own_cash_after + total_assets_after
        cash_after = float((total_assets_val - margin_used_after).quantize(Decimal("0.01")))
        cost_before = float(old_cost_price)
        old_total_cost = Decimal(str(old_shares)) * old_cost_price
        removed_cost = Decimal(str(sell_shares)) * old_cost_price
        sell_realized_pnl = None

        with conn.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*) FROM public.stock_trades
                WHERE ts_code=%s AND trade_type IN ('买入', '融资买入')
                  AND DATE(trade_date)=%s AND trade_date > %s
            """, (ts_code, trade_time.date(), trade_time))
            is_intraday = (cur.fetchone() or [0])[0] > 0
        is_pending_close = remaining_shares == 0 and _is_before_t0_deadline(trade_time)

        if remaining_shares > 0:
            remaining_cost = old_total_cost - removed_cost
            new_avg = (remaining_cost / Decimal(str(remaining_shares))).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            cost_after = float(new_avg)
        else:
            new_avg = Decimal("0")
            cost_after = 0.0
            if not is_intraday and not is_pending_close:
                sell_realized_pnl = float(
                    (net_proceeds - old_total_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                )

        # Write trade
        code_val = ts_code.split('.')[0] if '.' in ts_code else ts_code
        sell_trade_type = '融资平仓' if margin_repaid > 0 else '卖出'
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO public.stock_trades
                    (code, ts_code, name, trade_type, quantity, price, trade_date, notes, idempotency_key)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (idempotency_key) DO NOTHING
            """, (
                code_val,
                ts_code,
                name,
                sell_trade_type,
                sell_shares,
                price_d,
                trade_time,
                f"fund_source={fund_source};margin_repaid={float(margin_repaid):.2f}",
                source_trade_id,
            ))
            cur.execute("""
                INSERT INTO public.stock_operation_log
                    (ts_code, name, operation_type, shares, price, trade_time, notes,
                     shares_before, shares_after, cost_before, cost_after,
                     net_proceeds, trade_fee,
                     realized_pnl, is_intraday_t, source_trade_id)
                VALUES (%s,%s,'sell',%s,%s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,
                        %s, %s, %s)
                ON CONFLICT (source_trade_id, operation_type, trade_time)
                    WHERE source_trade_id IS NOT NULL DO NOTHING
                RETURNING id
            """, (
                ts_code,
                name,
                sell_shares,
                float(price_d),
                trade_time,
                f"fund_source={fund_source};margin_repaid={float(margin_repaid):.2f}",
                shares_before,
                remaining_shares,
                cost_before,
                cost_after,
                float(net_proceeds),
                float(sell_cost),
                sell_realized_pnl,
                is_intraday or is_pending_close,
                source_trade_id,
            ))
            inserted = cur.fetchone()
            if inserted is None:
                conn.rollback()
                print(f"操作日志已存在 (ts_code={ts_code}, operation_type=sell, trade_time={trade_time})，持仓变更已中止")
                return {
                    'error': 'duplicate_operation_log',
                    'action': 'sell',
                    'ts_code': ts_code,
                    'message': '操作日志已存在，持仓变更已中止以避免数据不一致',
                }

        # Carry state machine
        # carry 使用已实现盈亏口径，盈利为正，亏损为负。
        carry_amount_val = float((net_proceeds - removed_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        carry_shares_val = sell_shares
        carry_generated = True

        should_store_pending_carry = remaining_shares > 0 or is_intraday or is_pending_close

        if remaining_shares > 0:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE public.portfolio_holding
                    SET shares=%s,
                        cost_price=%s,
                        status='active',
                        update_time=now()
                    WHERE id=%s
                """, (remaining_shares, new_avg, holding_id))
        else:
            # Fully cleared
            fully_cleared = True
            realized_pnl = sell_realized_pnl

            # Book realized event
            if realized_pnl is not None:
                _book_realized_event(conn, trade_time, ts_code, name, sell_shares, price_d, carry_amount_val)

            # Keep zero-share holding row so lifecycle status remains queryable.
            close_status = PENDING_CLOSE_STATUS if is_pending_close else 'closed'
            if close_status == 'closed':
                _insert_holding_history_record(
                    conn,
                    ts_code=ts_code,
                    name=name,
                    shares=old_shares,
                    cost_price=old_cost_price,
                    current_price=price_d,
                    pnl=Decimal(str(carry_amount_val or 0)),
                    pnl_pct=Decimal(str(holding.get('pnl_pct') or 0)),
                    buy_date=holding.get('buy_date'),
                    sell_date=trade_time.date(),
                    peak_price=(
                        Decimal(str(holding['peak_price']))
                        if holding.get('peak_price') is not None
                        else None
                    ),
                    trailing_stop_price=(
                        Decimal(str(holding['trailing_stop_price']))
                        if holding.get('trailing_stop_price') is not None
                        else None
                    ),
                    source_trade_id=source_trade_id,
                    close_reason='sell_fully_cleared',
                    holding_update_time=holding.get('update_time'),
                )
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.portfolio_holding
                    SET shares=0,
                        cost_price=0,
                        current_price=%s,
                        pnl=0,
                        pnl_pct=0,
                        status=%s,
                        sell_date=%s,
                        update_time=now()
                    WHERE id=%s
                    """,
                    (price_d, close_status, trade_time.date(), holding_id),
                )

            # Settle pending carry
            if not is_intraday and not is_pending_close:
                with conn.cursor() as cur:
                    cur.execute("UPDATE public.pending_carry SET status='settled', cleared_at=now() WHERE ts_code=%s AND status='pending'", (ts_code,))

        if should_store_pending_carry:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO public.pending_carry (
                        ts_code, name, carry_shares, carry_amount, status, source_trade_id, sell_trade_time
                    )
                    VALUES (%s,%s,%s,%s,'pending',%s,%s)
                """, (ts_code, name, sell_shares, carry_amount_val, source_trade_id, trade_time))

    # Recompute total_assets after all holding/cash changes are applied
    total_assets_val = own_cash_after + _compute_total_holdings_market_value(conn)
    cash_after_breakdown = write_cash_breakdown(
        conn, own_cash_after, margin_used_after, total_assets=total_assets_val
    )

    conn.commit()

    return {
        'action': action,
        'ts_code': ts_code,
        'name': name,
        'shares': shares,
        'price': float(price_d),
        'fee': float(fee),
        'net_amount': float(net_cost) if action == 'buy' else float(net_proceeds),
        'cash_before': cash_before,
        'cash_after': cash_after,
        'fund_source': fund_source,
        'own_cash_before': float(cash_before_breakdown.own_cash),
        'own_cash_after': float(cash_after_breakdown.own_cash),
        'margin_used_before': float(cash_before_breakdown.margin_used),
        'margin_used_after': float(cash_after_breakdown.margin_used),
        'margin_debt_before': float(cash_before_breakdown.margin_debt),
        'margin_debt_after': float(cash_after_breakdown.margin_debt),
        'net_assets_before': float(cash_before_breakdown.net_assets),
        'net_assets_after': float(cash_after_breakdown.net_assets),
        'total_assets_before': float(cash_before_breakdown.total_assets),
        'total_assets_after': float(cash_after_breakdown.total_assets),
        'margin_delta': float(margin_delta),
        'margin_repaid': float(margin_repaid),
        'realized_pnl': realized_pnl,
        'fully_cleared': fully_cleared,
        'pending_close': bool(action == 'sell' and is_pending_close),
        'carry_generated': carry_generated,
        'carry_amount': carry_amount_val,
        'carry_shares': carry_shares_val,
        'carry_consumed': carry_consumed,
    }
