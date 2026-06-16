"""实际 outcome 追踪。

从 sf.live_trading_pool、public.stock_trades 补齐成交与持仓结果，
并尽量复用 stock_position_cycles / pnl_score 现有结果，不重复建设 PnL 计算链路。
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.feedback import DecisionRecord
from skills.SupremeFormless.core.hindsight import HindsightStore
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score


SELL_ACTIONS = {"sell", "stop_loss", "trailing_stop"}


def _normalize_ts_code(value: Any) -> str:
    text = str(value or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        return text
    return f"{text}.SH" if text.startswith("6") else f"{text}.SZ"


def _base_code(ts_code: str) -> str:
    return str(ts_code or "").split(".", 1)[0]


def _safe_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y%m%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def _normalize_trade_type(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"buy", "买入"}:
        return "买入"
    if text in {"sell", "卖出"}:
        return "卖出"
    return text


def _is_uuid(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        from uuid import UUID

        UUID(text)
    except (TypeError, ValueError):
        return False
    return True


def _write_outcome_validation(
    record: DecisionRecord,
    outcome: dict[str, Any],
    conn: psycopg.Connection | None = None,
) -> str | None:
    hindsight_id = record.metadata.get("hindsight_id")
    if not _is_uuid(hindsight_id):
        return None
    decision_id = record.metadata.get("hindsight_decision_id")
    if not _is_uuid(decision_id):
        decision_id = None
    result_status = "pass" if outcome.get("matched_trade_id") or outcome.get("actual_price") is not None else "watch"
    try:
        store = HindsightStore(conn=conn)
        validation_id = store.write_validation(
            hindsight_id=str(hindsight_id),
            decision_id=str(decision_id) if decision_id else None,
            validation_type="outcome",
            validator_role="system",
            tool_name="analysis.hindsight.outcome_tracker",
            result_status=result_status,
            metrics=outcome,
        )
        if outcome.get("matched_trade_id"):
            store.write_trade_link(
                hindsight_id=str(hindsight_id),
                decision_id=str(decision_id) if decision_id else None,
                ts_code=record.ts_code,
                legacy_trade_ref=f"public.stock_trades:{outcome.get('matched_trade_id')}",
            )
        if conn is None:
            store.commit()
        return validation_id
    except Exception:
        return None


@contextmanager
def db_connection(conn: psycopg.Connection | None = None) -> Iterator[psycopg.Connection]:
    if conn is not None:
        yield conn
        return
    fresh = psycopg.connect(get_db_url(), row_factory=dict_row)
    try:
        yield fresh
    finally:
        fresh.close()


def _table_exists(conn: psycopg.Connection, schema: str, table: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = %s AND table_name = %s
            LIMIT 1
            """,
            (schema, table),
        )
        return cur.fetchone() is not None


def _fetch_columns(conn: psycopg.Connection, schema: str, table: str) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema, table),
        )
        return {str(row["column_name"]) for row in cur.fetchall()}


def _fetch_trade_history(conn: psycopg.Connection, ts_code: str) -> list[dict[str, Any]]:
    if not _table_exists(conn, "public", "stock_trades"):
        return []
    columns = _fetch_columns(conn, "public", "stock_trades")
    code_expr = (
        "COALESCE(NULLIF(ts_code, ''), code)"
        if {"ts_code", "code"}.issubset(columns)
        else ("ts_code" if "ts_code" in columns else "code")
    )
    if not code_expr:
        return []
    qty_expr = "quantity" if "quantity" in columns else ("shares" if "shares" in columns else "NULL")
    trade_ts_expr = (
        "COALESCE(trade_time, trade_date::timestamp)"
        if {"trade_time", "trade_date"}.issubset(columns)
        else ("trade_time" if "trade_time" in columns else "trade_date::timestamp")
    )
    price_expr = "price" if "price" in columns else "NULL"
    notes_expr = "notes" if "notes" in columns else "NULL"
    created_expr = "created_at" if "created_at" in columns else "NULL"
    name_expr = "name" if "name" in columns else "NULL"
    id_expr = "id" if "id" in columns else "NULL"

    query = f"""
        SELECT
            {id_expr} AS trade_id,
            {code_expr} AS ts_code,
            {name_expr} AS name,
            trade_type,
            {qty_expr} AS quantity,
            {price_expr} AS price,
            {trade_ts_expr} AS trade_ts,
            {notes_expr} AS notes,
            {created_expr} AS created_at
        FROM public.stock_trades
        WHERE split_part({code_expr}, '.', 1) = %s
        ORDER BY {trade_ts_expr} NULLS LAST, {created_expr} NULLS LAST, {id_expr} NULLS LAST
    """

    with conn.cursor() as cur:
        cur.execute(query, (_base_code(ts_code),))
        rows = []
        for row in cur.fetchall():
            rows.append(
                {
                    "trade_id": row.get("trade_id"),
                    "ts_code": _normalize_ts_code(row.get("ts_code") or ts_code),
                    "name": str(row.get("name") or ""),
                    "trade_type": _normalize_trade_type(row.get("trade_type")),
                    "quantity": _safe_int(row.get("quantity")) or 0,
                    "price": _safe_float(row.get("price")),
                    "trade_dt": _to_datetime(row.get("trade_ts")),
                    "notes": str(row.get("notes") or ""),
                }
            )
        return rows


def _fetch_live_position(conn: psycopg.Connection, ts_code: str) -> dict[str, Any] | None:
    if not _table_exists(conn, "sf", "live_trading_pool"):
        return None
    columns = _fetch_columns(conn, "sf", "live_trading_pool")
    wanted = [
        "id",
        "ts_code",
        "name",
        "status",
        "cost_price",
        "current_price",
        "filled_shares",
        "intent_shares",
        "intent_price",
        "peak_price",
        "trailing_stop_price",
        "signal_source",
        "updated_at",
    ]
    select_clause = ", ".join(
        f"{column} AS {column}" if column in columns else f"NULL AS {column}" for column in wanted
    )
    order_parts: list[str] = []
    if "updated_at" in columns:
        order_parts.append("updated_at DESC NULLS LAST")
    if "id" in columns:
        order_parts.append("id DESC NULLS LAST")
    order_clause = ", ".join(order_parts) or "ts_code"

    query = f"""
        SELECT {select_clause}
        FROM sf.live_trading_pool
        WHERE split_part(ts_code, '.', 1) = %s
        ORDER BY {order_clause}
        LIMIT 1
    """
    with conn.cursor() as cur:
        cur.execute(query, (_base_code(ts_code),))
        row = cur.fetchone()
    if not row:
        return None
    return {
        "ts_code": _normalize_ts_code(row.get("ts_code") or ts_code),
        "name": str(row.get("name") or ""),
        "position_status": str(row.get("status") or "unknown"),
        "cost_price": _safe_float(row.get("cost_price")),
        "current_price": _safe_float(row.get("current_price")),
        "filled_shares": _safe_int(row.get("filled_shares")),
        "intent_shares": _safe_int(row.get("intent_shares")),
        "intent_price": _safe_float(row.get("intent_price")),
        "peak_price": _safe_float(row.get("peak_price")),
        "trailing_stop_price": _safe_float(row.get("trailing_stop_price")),
        "signal_source": str(row.get("signal_source") or ""),
        "updated_at": row.get("updated_at"),
    }


def _build_cycle_payload(
    row: dict[str, Any],
    ts_code: str,
    *,
    match_source: str,
) -> dict[str, Any]:
    buy_amount = _safe_float(row.get("buy_amount"))
    sell_amount = _safe_float(row.get("sell_amount"))
    pnl_amount = None
    if buy_amount is not None and sell_amount is not None:
        pnl_amount = round(sell_amount - buy_amount, 4)
    return {
        "ts_code": _normalize_ts_code(row.get("ts_code") or ts_code),
        "open_date": str(row.get("open_date") or ""),
        "close_date": str(row.get("close_date") or ""),
        "holding_days": _safe_int(row.get("hold_days")),
        "pnl": pnl_amount,
        "pnl_pct": _safe_float(row.get("pnl_pct")),
        "source_sell_id": row.get("source_sell_id"),
        "source_buy_id": row.get("source_buy_id"),
        "cycle_match_source": match_source,
    }


def _fetch_latest_cycle(conn: psycopg.Connection, ts_code: str) -> dict[str, Any] | None:
    if not _table_exists(conn, "public", "stock_position_cycles"):
        return None
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ts_code, open_date, close_date, hold_days, buy_amount, sell_amount,
                   pnl_pct, source_sell_id, source_buy_id
            FROM public.stock_position_cycles
            WHERE split_part(ts_code, '.', 1) = %s
            ORDER BY close_date DESC, lot_seq DESC
            LIMIT 1
            """,
            (_base_code(ts_code),),
        )
        row = cur.fetchone()
    return _build_cycle_payload(row, ts_code, match_source="latest") if row else None


def _fetch_cycle_for_trade(
    conn: psycopg.Connection,
    ts_code: str,
    action: str,
    matched_trade_id: Any,
) -> dict[str, Any] | None:
    if not _table_exists(conn, "public", "stock_position_cycles"):
        return None

    normalized_trade_id = _safe_int(matched_trade_id)
    if normalized_trade_id in (None, 0):
        return _fetch_latest_cycle(conn, ts_code)

    source_column = "source_sell_id" if action in SELL_ACTIONS else "source_buy_id"
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT ts_code, open_date, close_date, hold_days, buy_amount, sell_amount,
                   pnl_pct, source_sell_id, source_buy_id
            FROM public.stock_position_cycles
            WHERE split_part(ts_code, '.', 1) = %s
              AND {source_column} = %s
            ORDER BY close_date DESC, lot_seq DESC
            LIMIT 1
            """,
            (_base_code(ts_code), normalized_trade_id),
        )
        row = cur.fetchone()

    if row:
        return _build_cycle_payload(row, ts_code, match_source="matched_trade_id")
    return _fetch_latest_cycle(conn, ts_code)


def _match_trade(record: DecisionRecord, trades: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not trades:
        return None
    target_side = "买入" if record.action == "buy" else "卖出"
    candidates = [trade for trade in trades if trade.get("trade_type") == target_side]
    if not candidates:
        return None
    target_dt = _to_datetime(record.trade_date) or datetime.min

    def rank(trade: dict[str, Any]) -> tuple[int, float]:
        trade_dt = trade.get("trade_dt") or datetime.min
        delta = (trade_dt - target_dt).total_seconds()
        priority = 0 if delta >= 0 else 1
        return priority, abs(delta)

    return sorted(candidates, key=rank)[0]


def _infer_actual_trigger(record: DecisionRecord, matched_trade: dict[str, Any] | None) -> str:
    if record.actual_trigger:
        return record.actual_trigger
    if not matched_trade:
        return "not_triggered"
    notes = str(matched_trade.get("notes") or "").lower()
    if record.strategy_type == "stop_loss" and "stop" in notes:
        return "stop_loss"
    if record.strategy_type == "trailing_stop" and "trail" in notes:
        return "trailing_stop"
    if record.strategy_type == "profit_take" and any(word in notes for word in ("profit", "take", "止盈")):
        return "profit_take"
    return record.strategy_type if record.action in SELL_ACTIONS else matched_trade.get("trade_type") or "executed"


def _derive_mark_to_market(live_row: dict[str, Any] | None) -> tuple[float | None, float | None]:
    if not live_row:
        return None, None
    cost_price = _safe_float(live_row.get("cost_price"))
    current_price = _safe_float(live_row.get("current_price"))
    shares = _safe_int(live_row.get("filled_shares"))
    if cost_price in (None, 0.0) or current_price is None or shares in (None, 0):
        return None, None
    pnl = round((current_price - cost_price) * shares, 4)
    pnl_pct = round((current_price - cost_price) / cost_price * 100, 4)
    return pnl, pnl_pct


def _date_diff_days(start_value: Any, end_value: Any) -> int | None:
    start_dt = _to_datetime(start_value)
    end_dt = _to_datetime(end_value)
    if start_dt is None or end_dt is None:
        return None
    return max((end_dt.date() - start_dt.date()).days, 0)


def _find_trade_by_id(trades: list[dict[str, Any]], trade_id: Any) -> dict[str, Any] | None:
    normalized_trade_id = _safe_int(trade_id)
    if normalized_trade_id in (None, 0):
        return None
    for trade in trades:
        if _safe_int(trade.get("trade_id")) == normalized_trade_id:
            return trade
    return None


def _find_corresponding_buy_trade(
    trades: list[dict[str, Any]],
    sell_trade: dict[str, Any] | None,
    cycle: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not sell_trade or sell_trade.get("trade_type") != "卖出":
        return None

    cycle_buy_trade = _find_trade_by_id(trades, (cycle or {}).get("source_buy_id"))
    if cycle_buy_trade:
        return cycle_buy_trade

    target_sell_id = _safe_int(sell_trade.get("trade_id"))
    open_lots: list[dict[str, Any]] = []
    for trade in trades:
        trade_type = trade.get("trade_type")
        quantity = _safe_int(trade.get("quantity")) or 0
        if quantity <= 0:
            continue

        if trade_type == "买入":
            open_lots.append({"trade": trade, "remaining": quantity})
            continue

        if trade_type != "卖出":
            continue

        remaining_sell = quantity
        while remaining_sell > 0 and open_lots:
            buy_lot = open_lots[0]
            matched_qty = min(remaining_sell, int(buy_lot["remaining"]))
            is_target_sell = (
                _safe_int(trade.get("trade_id")) == target_sell_id if target_sell_id not in (None, 0) else trade is sell_trade
            )
            if is_target_sell and matched_qty > 0:
                return buy_lot["trade"]

            buy_lot["remaining"] = int(buy_lot["remaining"]) - matched_qty
            remaining_sell -= matched_qty
            if buy_lot["remaining"] == 0:
                open_lots.pop(0)
    return None


def _resolve_holding_days(
    record: DecisionRecord,
    matched_trade: dict[str, Any] | None,
    cycle: dict[str, Any] | None,
    trades: list[dict[str, Any]],
    as_of_date: str | None,
) -> int | None:
    if record.holding_days is not None:
        return record.holding_days

    if record.action in SELL_ACTIONS:
        if not matched_trade:
            return None

        if (cycle or {}).get("cycle_match_source") == "matched_trade_id":
            cycle_days = _date_diff_days((cycle or {}).get("open_date"), (cycle or {}).get("close_date"))
            if cycle_days is not None:
                return cycle_days

        buy_trade = _find_corresponding_buy_trade(trades, matched_trade, cycle=cycle)
        sell_dt = matched_trade.get("trade_dt") or _to_datetime(record.trade_date)
        if buy_trade and sell_dt is not None:
            return _date_diff_days(buy_trade.get("trade_dt"), sell_dt)
        return None

    if cycle and cycle.get("holding_days") is not None:
        return _safe_int(cycle.get("holding_days"))

    start_dt = matched_trade.get("trade_dt") if matched_trade else _to_datetime(record.trade_date)
    end_dt = _to_datetime(as_of_date) or datetime.now()
    if start_dt is None:
        return None
    return max((end_dt.date() - start_dt.date()).days, 0)


def track_outcome(
    record: DecisionRecord | dict[str, Any],
    conn: psycopg.Connection | None = None,
    as_of_date: str | None = None,
) -> dict[str, Any]:
    normalized = record if isinstance(record, DecisionRecord) else DecisionRecord.from_dict(record)
    with db_connection(conn) as active_conn:
        trades = _fetch_trade_history(active_conn, normalized.ts_code)
        live_row = _fetch_live_position(active_conn, normalized.ts_code)
        matched_trade = _match_trade(normalized, trades)
        cycle = _fetch_cycle_for_trade(
            active_conn,
            normalized.ts_code,
            normalized.action,
            matched_trade.get("trade_id") if matched_trade else None,
        )

        actual_price = normalized.actual_price
        if actual_price is None and matched_trade:
            actual_price = _safe_float(matched_trade.get("price"))

        actual_shares = normalized.actual_shares
        if actual_shares is None and matched_trade:
            actual_shares = _safe_int(matched_trade.get("quantity"))
        if actual_shares is None and live_row:
            actual_shares = _safe_int(live_row.get("filled_shares"))

        pnl = normalized.pnl
        pnl_pct = normalized.pnl_pct
        holding_days = _resolve_holding_days(
            normalized,
            matched_trade,
            cycle,
            trades,
            as_of_date,
        )
        if cycle:
            pnl = pnl if pnl is not None else cycle.get("pnl")
            pnl_pct = pnl_pct if pnl_pct is not None else cycle.get("pnl_pct")

        mark_pnl, mark_pnl_pct = _derive_mark_to_market(live_row)
        if pnl is None:
            pnl = mark_pnl
        if pnl_pct is None:
            pnl_pct = mark_pnl_pct

        try:
            pnl_score_value, pnl_level, _ = calc_pnl_score(normalized.ts_code)
        except Exception:
            pnl_score_value, pnl_level = None, None

        outcome = {
            "decision_id": normalized.decision_id,
            "ts_code": normalized.ts_code,
            "matched_trade_id": matched_trade.get("trade_id") if matched_trade else None,
            "matched_trade_type": matched_trade.get("trade_type") if matched_trade else None,
            "matched_trade_date": matched_trade.get("trade_dt") if matched_trade else None,
            "actual_price": actual_price,
            "actual_shares": actual_shares,
            "actual_trigger": _infer_actual_trigger(normalized, matched_trade),
            "position_status": (
                "closed" if normalized.action in SELL_ACTIONS and matched_trade else None
            )
            or (live_row or {}).get("position_status")
            or "unknown",
            "current_price": (live_row or {}).get("current_price"),
            "cost_price": (live_row or {}).get("cost_price"),
            "filled_shares": (live_row or {}).get("filled_shares"),
            "peak_price": (live_row or {}).get("peak_price"),
            "trailing_stop_price": (live_row or {}).get("trailing_stop_price"),
            "signal_source": (live_row or {}).get("signal_source"),
            "pnl": pnl,
            "pnl_pct": pnl_pct,
            "holding_days": holding_days,
            "pnl_score": pnl_score_value,
            "pnl_level": pnl_level,
            "trade_history_count": len(trades),
        }
        validation_id = _write_outcome_validation(normalized, outcome, conn=active_conn)
        if validation_id:
            outcome["hindsight_validation_id"] = validation_id
        if conn is None:
            active_conn.commit()
        return outcome


def track_outcomes(
    records: list[DecisionRecord | dict[str, Any]],
    conn: psycopg.Connection | None = None,
    as_of_date: str | None = None,
) -> list[dict[str, Any]]:
    with db_connection(conn) as active_conn:
        results = [track_outcome(record, conn=active_conn, as_of_date=as_of_date) for record in records]
        if conn is None:
            active_conn.commit()
        return results
