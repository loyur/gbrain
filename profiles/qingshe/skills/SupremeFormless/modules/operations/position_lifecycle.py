from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import psycopg
from psycopg.rows import dict_row

import sys

WORKSPACE_ROOT = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

try:
    from skills.SupremeFormless.core.settings import get_db_url
except ImportError:  # pragma: no cover - graceful fallback for partial envs
    get_db_url = None  # type: ignore[assignment]

VALID_POSITION_STATUS = {"candidate", "active", "exiting", "pending_close", "closed", "cancelled"}
STATUS_CHECK_CONSTRAINT = "portfolio_holding_status_check"
TS_CODE_UNIQUE_CONSTRAINT = "uq_portfolio_holding_ts_code"
ACTIVE_TS_CODE_UNIQUE_INDEX = "uq_portfolio_holding_active_ts_code"


def _normalize_ts_code(value: Any) -> str:
    text = str(value or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        code, suffix = text.split(".", 1)
        code = "".join(ch for ch in code if ch.isdigit())[-6:]
        suffix = suffix[:2]
        if len(code) == 6 and suffix in {"SH", "SZ"}:
            return f"{code}.{suffix}"
    digits = "".join(ch for ch in text if ch.isdigit())[-6:]
    if len(digits) != 6:
        return text
    suffix = "SH" if digits.startswith(("5", "6", "9")) else "SZ"
    return f"{digits}.{suffix}"


@contextmanager
def _managed_connection(conn: Optional[psycopg.Connection] = None) -> Iterator[tuple[psycopg.Connection, bool]]:
    external = conn is not None
    db_conn = conn
    if db_conn is None:
        if get_db_url is None:
            raise RuntimeError("skills.SupremeFormless.core.settings.get_db_url() unavailable")
        db_conn = psycopg.connect(get_db_url())
    try:
        yield db_conn, external
    finally:
        if not external and db_conn is not None:
            db_conn.close()


def _holding_days_from_buy_date(buy_date: Optional[date]) -> Optional[int]:
    if buy_date is None:
        return None
    return max((date.today() - buy_date).days, 0)


def ensure_lifecycle_schema(conn, commit: bool = True) -> None:
    with _managed_connection(conn) as (db_conn, external):
        with db_conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS public.portfolio_holding (
                    id BIGSERIAL PRIMARY KEY,
                    ts_code TEXT NOT NULL,
                    name TEXT,
                    shares INT DEFAULT 0,
                    cost_price NUMERIC(14,4) DEFAULT 0,
                    current_price NUMERIC(14,4) DEFAULT 0,
                    pnl NUMERIC(14,2) DEFAULT 0,
                    pnl_pct NUMERIC(8,4) DEFAULT 0,
                    update_time TIMESTAMP DEFAULT now(),
                    peak_price NUMERIC(14,4),
                    trailing_stop_price NUMERIC(14,4)
                )
                """
            )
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
                f"ALTER TABLE public.portfolio_holding DROP CONSTRAINT IF EXISTS {TS_CODE_UNIQUE_CONSTRAINT}"
            )
            cur.execute("ALTER TABLE public.portfolio_holding ADD COLUMN IF NOT EXISTS buy_date DATE")
            cur.execute("ALTER TABLE public.portfolio_holding ADD COLUMN IF NOT EXISTS sell_date DATE")
            cur.execute("ALTER TABLE public.portfolio_holding ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'active'")
            cur.execute("UPDATE public.portfolio_holding SET status = 'active' WHERE status IS NULL")
            cur.execute("ALTER TABLE public.portfolio_holding ALTER COLUMN status SET DEFAULT 'active'")
            cur.execute(
                f"ALTER TABLE public.portfolio_holding DROP CONSTRAINT IF EXISTS {STATUS_CHECK_CONSTRAINT}"
            )
            cur.execute(
                f"""
                ALTER TABLE public.portfolio_holding
                ADD CONSTRAINT {STATUS_CHECK_CONSTRAINT}
                CHECK (status IN ('candidate', 'active', 'exiting', 'pending_close', 'closed', 'cancelled'))
                """
            )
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
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS public.position_lifecycle_events (
                    id SERIAL PRIMARY KEY,
                    ts_code TEXT NOT NULL,
                    name TEXT,
                    from_status TEXT,
                    to_status TEXT NOT NULL,
                    trigger_event TEXT,
                    price NUMERIC(14,4),
                    shares INT,
                    pnl_at_transition NUMERIC(14,2),
                    pnl_pct_at_transition NUMERIC(8,4),
                    holding_days INT,
                    notes TEXT,
                    created_at TIMESTAMP DEFAULT now()
                )
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_position_lifecycle_events_ts_code_created_at
                    ON public.position_lifecycle_events (ts_code, created_at)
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
                CREATE UNIQUE INDEX IF NOT EXISTS {ACTIVE_TS_CODE_UNIQUE_INDEX}
                    ON public.portfolio_holding (ts_code)
                    WHERE status = 'active'
                """
            )
        if commit and not external:
            db_conn.commit()


def get_position_status(ts_code: str, conn=None) -> str:
    normalized_code = _normalize_ts_code(ts_code)
    if not normalized_code:
        return "candidate"

    with _managed_connection(conn) as (db_conn, _):
        ensure_lifecycle_schema(db_conn)
        with db_conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT status
                FROM public.portfolio_holding
                WHERE ts_code = %s
                  AND COALESCE(status, 'active') NOT IN ('closed', 'cancelled')
                ORDER BY CASE COALESCE(status, 'active')
                             WHEN 'active' THEN 0
                             WHEN 'exiting' THEN 1
                             WHEN 'pending_close' THEN 2
                             WHEN 'candidate' THEN 3
                             ELSE 4
                         END,
                         buy_date DESC NULLS LAST,
                         id DESC
                LIMIT 1
                """,
                (normalized_code,),
            )
            row = cur.fetchone()
            if row and row.get("status"):
                return str(row["status"])
            cur.execute(
                """
                SELECT to_status
                FROM public.position_lifecycle_events
                WHERE ts_code = %s
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (normalized_code,),
            )
            event_row = cur.fetchone()
            if event_row and event_row.get("to_status"):
                return str(event_row["to_status"])
    return "candidate"


def _transition_position_internal(
    ts_code: str,
    name: Optional[str],
    to_status: str,
    trigger_event: str,
    *,
    price=None,
    shares=None,
    pnl=None,
    pnl_pct=None,
    notes=None,
    conn=None,
    holding_days_override: Optional[int] = None,
) -> bool:
    normalized_code = _normalize_ts_code(ts_code)
    target_status = str(to_status or "").strip().lower()
    if not normalized_code or target_status not in VALID_POSITION_STATUS:
        return False

    with _managed_connection(conn) as (db_conn, external):
        try:
            ensure_lifecycle_schema(db_conn)
            with db_conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT id, ts_code, name, buy_date, sell_date, status
                    FROM public.portfolio_holding
                    WHERE ts_code = %s
                      AND COALESCE(status, 'active') NOT IN ('closed', 'cancelled')
                    ORDER BY CASE COALESCE(status, 'active')
                                 WHEN 'active' THEN 0
                                 WHEN 'exiting' THEN 1
                                 WHEN 'pending_close' THEN 2
                                 WHEN 'candidate' THEN 3
                                 ELSE 4
                             END,
                             buy_date DESC NULLS LAST,
                             id DESC
                    LIMIT 1
                    FOR UPDATE NOWAIT
                    """,
                    (normalized_code,),
                )
                row = cur.fetchone()
                existing_name = row.get("name") if row else None
                from_status = str(row["status"]) if row and row.get("status") else None
                buy_date = row.get("buy_date") if row else None
                sell_date = row.get("sell_date") if row else None
                final_name = name or existing_name
                today = date.today()

                next_buy_date = buy_date
                next_sell_date = sell_date
                if target_status == "active":
                    next_buy_date = today
                    next_sell_date = None
                elif target_status in {"pending_close", "closed"}:
                    next_sell_date = today
                elif target_status == "candidate":
                    next_sell_date = None

                if row:
                    cur.execute(
                        """
                        UPDATE public.portfolio_holding
                        SET name = COALESCE(%s, name),
                            status = %s,
                            buy_date = %s,
                            sell_date = %s,
                            update_time = now()
                        WHERE id = %s
                        """,
                        (final_name, target_status, next_buy_date, next_sell_date, row["id"]),
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO public.portfolio_holding (
                            ts_code, name, status, buy_date, sell_date, update_time
                        )
                        VALUES (%s, %s, %s, %s, %s, now())
                        """,
                        (normalized_code, final_name, target_status, next_buy_date, next_sell_date),
                    )

                holding_days = holding_days_override
                if holding_days is None:
                    reference_buy_date = next_buy_date if target_status != "candidate" else None
                    holding_days = _holding_days_from_buy_date(reference_buy_date)

                cur.execute(
                    """
                    INSERT INTO public.position_lifecycle_events (
                        ts_code,
                        name,
                        from_status,
                        to_status,
                        trigger_event,
                        price,
                        shares,
                        pnl_at_transition,
                        pnl_pct_at_transition,
                        holding_days,
                        notes
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        normalized_code,
                        final_name,
                        from_status,
                        target_status,
                        trigger_event,
                        price,
                        shares,
                        pnl,
                        pnl_pct,
                        holding_days,
                        notes,
                    ),
                )
            if not external:
                db_conn.commit()
            return True
        except psycopg.errors.LockNotAvailable:
            db_conn.rollback()
            return False
        except Exception:
            db_conn.rollback()
            return False


def transition_position(
    ts_code,
    name,
    to_status,
    trigger_event,
    price=None,
    shares=None,
    pnl=None,
    pnl_pct=None,
    notes=None,
    conn=None,
) -> bool:
    return _transition_position_internal(
        ts_code,
        name,
        to_status,
        trigger_event,
        price=price,
        shares=shares,
        pnl=pnl,
        pnl_pct=pnl_pct,
        notes=notes,
        conn=conn,
    )


def get_position_timeline(ts_code: str, conn=None) -> List[Dict[str, Any]]:
    normalized_code = _normalize_ts_code(ts_code)
    if not normalized_code:
        return []

    with _managed_connection(conn) as (db_conn, _):
        ensure_lifecycle_schema(db_conn)
        with db_conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, ts_code, name, from_status, to_status, trigger_event,
                       price, shares, pnl_at_transition, pnl_pct_at_transition,
                       holding_days, notes, created_at
                FROM public.position_lifecycle_events
                WHERE ts_code = %s
                ORDER BY created_at ASC, id ASC
                """,
                (normalized_code,),
            )
            return [dict(row) for row in cur.fetchall()]


def get_lifecycle_summary(conn=None) -> List[Dict[str, Any]]:
    with _managed_connection(conn) as (db_conn, _):
        ensure_lifecycle_schema(db_conn)
        with db_conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT DISTINCT ON (e.ts_code)
                       e.ts_code,
                       COALESCE(h.name, e.name) AS name,
                       h.buy_date,
                       h.sell_date,
                       e.trigger_event,
                       e.price,
                       e.shares,
                       e.pnl_at_transition,
                       e.pnl_pct_at_transition,
                       e.holding_days,
                       e.notes,
                       e.created_at AS closed_at
                FROM public.position_lifecycle_events e
                LEFT JOIN LATERAL (
                    SELECT name, buy_date, sell_date
                    FROM public.portfolio_holding ph
                    WHERE ph.ts_code = e.ts_code
                    ORDER BY ph.update_time DESC NULLS LAST, ph.id DESC
                    LIMIT 1
                ) h ON TRUE
                WHERE e.to_status = 'closed'
                ORDER BY e.ts_code, e.created_at DESC, e.id DESC
                """
            )
            return [dict(row) for row in cur.fetchall()]


def close_position(ts_code, name, price, shares, pnl, pnl_pct, notes=None, conn=None) -> bool:
    normalized_code = _normalize_ts_code(ts_code)
    if not normalized_code:
        return False

    with _managed_connection(conn) as (db_conn, _):
        ensure_lifecycle_schema(db_conn)
        with db_conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT buy_date
                FROM public.portfolio_holding
                WHERE ts_code = %s
                  AND COALESCE(status, 'active') NOT IN ('closed', 'cancelled')
                ORDER BY CASE COALESCE(status, 'active')
                             WHEN 'active' THEN 0
                             WHEN 'exiting' THEN 1
                             WHEN 'pending_close' THEN 2
                             WHEN 'candidate' THEN 3
                             ELSE 4
                         END,
                         buy_date DESC NULLS LAST,
                         id DESC
                LIMIT 1
                """,
                (normalized_code,),
            )
            row = cur.fetchone()
            holding_days = _holding_days_from_buy_date(row.get("buy_date") if row else None)

        return _transition_position_internal(
            normalized_code,
            name,
            "closed",
            "sell",
            price=price,
            shares=shares,
            pnl=pnl,
            pnl_pct=pnl_pct,
            notes=notes,
            conn=db_conn,
            holding_days_override=holding_days,
        )


__all__ = [
    "VALID_POSITION_STATUS",
    "close_position",
    "ensure_lifecycle_schema",
    "get_lifecycle_summary",
    "get_position_status",
    "get_position_timeline",
    "transition_position",
]
