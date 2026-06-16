#!/usr/bin/env python3
"""Pure local simulated QMT trader.

This module does not import xtquant, does not use SSH, and only writes to:
- sf.trade_records
- sf.live_trading_pool
"""
from __future__ import annotations

import logging
from os import getenv
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from uuid import UUID, uuid4

from skills.SupremeFormless.core.settings import get_db_url

logger = logging.getLogger(__name__)

DEFAULT_SIM_INITIAL_CASH = Decimal("1000000")
LOT_SIZE = 100
MAX_DRAWDOWN_PCT = Decimal("-8")


@dataclass(frozen=True)
class SimTradeResult:
    """Result returned by simulated buy/sell methods."""

    success: bool
    action: str
    ts_code: str
    name: str
    quantity: int
    price: Decimal
    amount: Decimal
    dry_run: bool
    message: str
    trade_time: datetime = field(default_factory=datetime.now)
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "action": self.action,
            "ts_code": self.ts_code,
            "name": self.name,
            "quantity": self.quantity,
            "price": float(self.price),
            "amount": float(self.amount),
            "dry_run": self.dry_run,
            "message": self.message,
            "trade_time": self.trade_time.isoformat(),
            "details": self.details,
        }


def _to_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    if value in (None, ""):
        return default
    try:
        return Decimal(str(value))
    except Exception:
        return default


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _load_initial_cash() -> Decimal:
    value = _to_decimal(getenv("SF_SIM_INITIAL_CASH", "1000000"), DEFAULT_SIM_INITIAL_CASH)
    if value < 0:
        logger.warning(
            "SF_SIM_INITIAL_CASH is invalid (negative: %s); fallback to default 1,000,000",
            value,
        )
        return DEFAULT_SIM_INITIAL_CASH
    return value


def _import_psycopg():
    import psycopg
    from psycopg.rows import dict_row

    return psycopg, dict_row


class QMTSimTrader:
    """DB-backed simulated trader for the local sf schema."""

    def __init__(
        self,
        dry_run: bool = True,
        *,
        db_url: str | None = None,
        initial_cash: Decimal | float | int | str | None = None,
    ) -> None:
        self.dry_run = bool(dry_run)
        self.db_url = db_url or get_db_url()
        self.initial_cash = (
            _to_decimal(initial_cash, _load_initial_cash())
            if initial_cash is not None
            else _load_initial_cash()
        )

    def _connect(self):
        psycopg, dict_row = _import_psycopg()
        return psycopg.connect(self.db_url, row_factory=dict_row, connect_timeout=5)

    def _ensure_tables(self, conn: Any) -> None:
        """Create only the two simulation tables and their indexes."""
        with conn.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS sf")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS sf.live_trading_pool (
                    ts_code TEXT NOT NULL,
                    name TEXT,
                    cost_price NUMERIC(14,4),
                    current_price NUMERIC(14,4),
                    filled_shares INTEGER,
                    updated_at TIMESTAMPTZ DEFAULT NOW(),
                    peak_price NUMERIC(14,4) DEFAULT 0,
                    trailing_stop_price NUMERIC(14,4) DEFAULT 0,
                    signal_source VARCHAR(50) DEFAULT 'sim',
                    status VARCHAR(20) DEFAULT 'holding',
                    session_id VARCHAR(100),
                    ma20 NUMERIC(14,4),
                    ma60 NUMERIC(14,4),
                    bias20 NUMERIC(14,6),
                    ma20_breach_days INTEGER DEFAULT 0,
                    ma_observe_only BOOLEAN DEFAULT TRUE
                )
                """
            )
            for ddl in (
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS peak_price NUMERIC(14,4) DEFAULT 0",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS trailing_stop_price NUMERIC(14,4) DEFAULT 0",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS signal_source VARCHAR(50) DEFAULT 'sim'",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'holding'",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS session_id VARCHAR(100)",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS ma20 NUMERIC(14,4)",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS ma60 NUMERIC(14,4)",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS bias20 NUMERIC(14,6)",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS ma20_breach_days INTEGER DEFAULT 0",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS ma_observe_only BOOLEAN DEFAULT TRUE",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS entry_trend_score NUMERIC(6,2)",
                "ALTER TABLE sf.live_trading_pool ADD COLUMN IF NOT EXISTS entry_pnl_score NUMERIC(6,2)",
            ):
                cur.execute(ddl)
            cur.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_live_trading_pool_ts_code
                ON sf.live_trading_pool(ts_code)
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS sf.trade_records (
                    id UUID PRIMARY KEY,
                    ts_code VARCHAR(12) NOT NULL,
                    name VARCHAR(64),
                    trade_type VARCHAR(8) NOT NULL,
                    quantity INTEGER NOT NULL,
                    price NUMERIC(14,4) NOT NULL,
                    trade_date TIMESTAMP NOT NULL,
                    session_id UUID,
                    created_at TIMESTAMP DEFAULT NOW()
                )
                """
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_trade_records_ts_code ON sf.trade_records(ts_code)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_trade_records_session ON sf.trade_records(session_id)")

    def _safe_read(self, reader, fallback: Any) -> Any:
        try:
            return reader()
        except Exception as exc:
            if not self.dry_run:
                raise
            logger.warning("dry_run DB read failed, using fallback: %s", exc)
            return fallback

    def query_positions(self) -> list[dict[str, Any]]:
        """Return current simulated holdings from sf.live_trading_pool."""

        def read_positions() -> list[dict[str, Any]]:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT to_regclass('sf.live_trading_pool') AS table_name")
                    table_row = cur.fetchone()
                    if not table_row or table_row["table_name"] is None:
                        return []
                    cur.execute(
                        """
                        SELECT ts_code,
                               name,
                               COALESCE(filled_shares, 0)::int AS quantity,
                               COALESCE(filled_shares, 0)::int AS shares,
                               COALESCE(cost_price, 0)::float AS cost_price,
                               COALESCE(current_price, cost_price, 0)::float AS current_price,
                               COALESCE(peak_price, current_price, cost_price, 0)::float AS peak_price,
                               COALESCE(trailing_stop_price, 0)::float AS trailing_stop_price,
                               COALESCE(signal_source, 'sim') AS signal_source,
                               COALESCE(status, 'holding') AS status,
                               session_id,
                               ma20,
                               ma60,
                               bias20,
                               COALESCE(ma20_breach_days, 0)::int AS ma20_breach_days,
                               COALESCE(ma_observe_only, TRUE) AS ma_observe_only,
                               updated_at
                        FROM sf.live_trading_pool
                        WHERE COALESCE(status, 'holding') = 'holding'
                          AND COALESCE(filled_shares, 0) > 0
                        ORDER BY ts_code
                        """
                    )
                    return [dict(row) for row in cur.fetchall()]

        return self._safe_read(read_positions, [])

    def query_cash(self) -> Decimal:
        """Calculate simulated cash from initial cash plus sf.trade_records flow."""

        def read_cash() -> Decimal:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT to_regclass('sf.trade_records') AS table_name")
                    table_row = cur.fetchone()
                    if not table_row or table_row["table_name"] is None:
                        return _money(self.initial_cash)
                    cur.execute(
                        """
                        SELECT COALESCE(SUM(
                            CASE
                                WHEN lower(trade_type) IN ('buy', 'b') OR trade_type = '买入'
                                    THEN -1 * COALESCE(quantity, 0) * COALESCE(price, 0)
                                WHEN lower(trade_type) IN ('sell', 's') OR trade_type = '卖出'
                                    THEN COALESCE(quantity, 0) * COALESCE(price, 0)
                                ELSE 0
                            END
                        ), 0) AS cash_delta
                        FROM sf.trade_records
                        """
                    )
                    row = cur.fetchone()
                    return _money(self.initial_cash + _to_decimal(row["cash_delta"] if row else 0))

        return self._safe_read(read_cash, _money(self.initial_cash))

    def _account_drawdown_pct(self, positions: list[dict[str, Any]]) -> Decimal:
        cost_value = Decimal("0")
        market_value = Decimal("0")
        for pos in positions:
            shares = _to_decimal(pos.get("quantity", pos.get("shares", 0)))
            cost = _to_decimal(pos.get("cost_price"))
            current = _to_decimal(pos.get("current_price"), cost)
            if shares <= 0 or cost <= 0:
                continue
            cost_value += shares * cost
            market_value += shares * current
        if cost_value <= 0:
            return Decimal("0")
        return (market_value - cost_value) / cost_value * Decimal("100")

    def check_risk(
        self,
        *,
        action: str | None = None,
        ts_code: str | None = None,
        quantity: int | None = None,
        price: Decimal | float | int | str | None = None,
    ) -> dict[str, Any]:
        """Check A-share lot size, cash/position availability, and drawdown."""
        reasons: list[str] = []
        details: dict[str, Any] = {}
        normalized_action = str(action or "").lower().strip()
        qty = int(quantity or 0)
        px = _to_decimal(price)

        if normalized_action in {"buy", "sell"}:
            if qty <= 0:
                reasons.append("交易数量必须大于 0")
            if qty % LOT_SIZE != 0:
                reasons.append(f"A 股交易数量必须为 {LOT_SIZE} 股的整数倍")
            if px <= 0:
                reasons.append("交易价格必须大于 0")

        positions = self.query_positions()
        cash = self.query_cash()
        drawdown_pct = self._account_drawdown_pct(positions)
        details.update(
            {
                "cash": float(cash),
                "max_drawdown_pct": float(drawdown_pct),
                "holding_count": len(positions),
            }
        )

        if drawdown_pct <= MAX_DRAWDOWN_PCT:
            reasons.append(f"账户持仓回撤 {drawdown_pct:.2f}% 已触发 {MAX_DRAWDOWN_PCT}% 红线")

        if normalized_action == "buy":
            amount = _money(Decimal(qty) * px)
            details["order_amount"] = float(amount)
            if amount > cash:
                reasons.append(f"可用资金不足: 需 {amount:.2f}, 可用 {cash:.2f}")
        elif normalized_action == "sell":
            holding_qty = sum(
                int(pos.get("quantity", pos.get("shares", 0)) or 0)
                for pos in positions
                if str(pos.get("ts_code")) == str(ts_code)
            )
            details["holding_quantity"] = holding_qty
            if qty > holding_qty:
                reasons.append(f"持仓数量不足: 需卖出 {qty}, 当前 {holding_qty}")

        return {
            "allowed": not reasons,
            "reasons": reasons,
            "reason": "; ".join(reasons) if reasons else "风控检查通过",
            "details": details,
        }

    def buy(
        self,
        ts_code: str,
        name: str,
        quantity: int,
        price: Decimal | float | int | str,
        *,
        trade_time: datetime | None = None,
        session_id: UUID | str | None = None,
        entry_trend_score: float | None = None,
        entry_pnl_score: float | None = None,
    ) -> SimTradeResult:
        """Insert a buy record and upsert sf.live_trading_pool."""
        return self._execute_trade(
            action="buy",
            ts_code=ts_code,
            name=name,
            quantity=quantity,
            price=price,
            trade_time=trade_time,
            session_id=session_id,
            entry_trend_score=entry_trend_score,
            entry_pnl_score=entry_pnl_score,
        )

    def sell(
        self,
        ts_code: str,
        name: str,
        quantity: int,
        price: Decimal | float | int | str,
        *,
        trade_time: datetime | None = None,
        session_id: UUID | str | None = None,
    ) -> SimTradeResult:
        """Insert a sell record and reduce/delete sf.live_trading_pool.

        Note: quantity is normalized to the nearest 100-share lot
        (A-share minimum trading unit) before execution.
        """
        qty = int(quantity)
        normalized_qty = (qty // LOT_SIZE) * LOT_SIZE
        if normalized_qty <= 0:
            px = _to_decimal(price)
            return SimTradeResult(
                success=False,
                action="sell",
                ts_code=ts_code,
                name=name,
                quantity=0,
                price=px,
                amount=Decimal("0"),
                dry_run=self.dry_run,
                message=f"卖出数量 {qty} 不足 1 手（{LOT_SIZE} 股），已跳过",
            )
        if normalized_qty != qty:
            logger.info("卖出数量 %d 已归一化为 %d（%d 股整数倍）", qty, normalized_qty, LOT_SIZE)
        return self._execute_trade(
            action="sell",
            ts_code=ts_code,
            name=name,
            quantity=normalized_qty,
            price=price,
            trade_time=trade_time,
            session_id=session_id,
        )

    def _execute_trade(
        self,
        *,
        action: str,
        ts_code: str,
        name: str,
        quantity: int,
        price: Decimal | float | int | str,
        trade_time: datetime | None,
        session_id: UUID | str | None,
        entry_trend_score: float | None = None,
        entry_pnl_score: float | None = None,
    ) -> SimTradeResult:
        qty = int(quantity)
        px = _to_decimal(price)
        amount = _money(Decimal(qty) * px)
        when = trade_time or datetime.now()
        risk = self.check_risk(action=action, ts_code=ts_code, quantity=qty, price=px)
        if not risk["allowed"]:
            return SimTradeResult(
                success=False,
                action=action,
                ts_code=ts_code,
                name=name,
                quantity=qty,
                price=px,
                amount=amount,
                dry_run=self.dry_run,
                message=f"{action} 风控未通过: {risk['reason']}",
                trade_time=when,
                details={"risk": risk},
            )

        if self.dry_run:
            cash_delta = -amount if action == "buy" else amount
            return SimTradeResult(
                success=True,
                action=action,
                ts_code=ts_code,
                name=name,
                quantity=qty,
                price=px,
                amount=amount,
                dry_run=True,
                message=f"dry_run simulated {action}",
                trade_time=when,
                details={"risk": risk, "cash_delta": float(cash_delta)},
            )

        sid = self._normalize_session_id(session_id)
        with self._connect() as conn:
            self._ensure_tables(conn)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO sf.trade_records
                        (id, ts_code, name, trade_type, quantity, price, trade_date, session_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (uuid4(), ts_code, name, action, qty, px, when, sid),
                )
                if action == "buy":
                    self._upsert_buy_position(cur, ts_code, name, qty, px, sid,
                        entry_trend_score=entry_trend_score,
                        entry_pnl_score=entry_pnl_score,
                    )
                else:
                    self._reduce_sell_position(cur, ts_code, qty, px)
            conn.commit()

        return SimTradeResult(
            success=True,
            action=action,
            ts_code=ts_code,
            name=name,
            quantity=qty,
            price=px,
            amount=amount,
            dry_run=False,
            message=f"simulated {action} executed",
            trade_time=when,
            details={"session_id": str(sid), "risk": risk},
        )

    @staticmethod
    def _normalize_session_id(session_id: UUID | str | None) -> UUID:
        if session_id is None:
            return uuid4()
        if isinstance(session_id, UUID):
            return session_id
        return UUID(str(session_id))

    @staticmethod
    def _upsert_buy_position(
        cur: Any,
        ts_code: str,
        name: str,
        quantity: int,
        price: Decimal,
        session_id: UUID,
        *,
        entry_trend_score: float | None = None,
        entry_pnl_score: float | None = None,
    ) -> None:
        # Build column/value lists dynamically to include entry scores
        columns = ["ts_code", "name", "cost_price", "current_price", "filled_shares",
                   "updated_at", "peak_price", "signal_source", "status", "session_id"]
        values = [ts_code, name, price, price, quantity, "NOW()", price, "sim", "holding", str(session_id)]
        placeholders = ["%s", "%s", "%s", "%s", "%s", "NOW()", "%s", "%s", "%s", "%s"]
        set_clauses = [
            "name = EXCLUDED.name",
            """cost_price = CASE
                WHEN COALESCE(sf.live_trading_pool.filled_shares, 0) + EXCLUDED.filled_shares > 0
                THEN (
                    COALESCE(sf.live_trading_pool.filled_shares, 0)
                    * COALESCE(sf.live_trading_pool.cost_price, EXCLUDED.cost_price)
                    + EXCLUDED.filled_shares * EXCLUDED.cost_price
                ) / (COALESCE(sf.live_trading_pool.filled_shares, 0) + EXCLUDED.filled_shares)
                ELSE EXCLUDED.cost_price
            END""",
            "current_price = EXCLUDED.current_price",
            "filled_shares = COALESCE(sf.live_trading_pool.filled_shares, 0) + EXCLUDED.filled_shares",
            "updated_at = NOW()",
            "peak_price = GREATEST(COALESCE(sf.live_trading_pool.peak_price, 0), EXCLUDED.current_price)",
            "signal_source = 'sim'",
            "status = 'holding'",
            "session_id = EXCLUDED.session_id",
        ]
        if entry_trend_score is not None:
            columns.append("entry_trend_score")
            values.append(entry_trend_score)
            placeholders.append("%s")
            set_clauses.append("entry_trend_score = COALESCE(sf.live_trading_pool.entry_trend_score, EXCLUDED.entry_trend_score)")
        if entry_pnl_score is not None:
            columns.append("entry_pnl_score")
            values.append(entry_pnl_score)
            placeholders.append("%s")
            set_clauses.append("entry_pnl_score = COALESCE(sf.live_trading_pool.entry_pnl_score, EXCLUDED.entry_pnl_score)")

        params: list[Any] = []
        for v in values:
            if v == "NOW()":
                continue
            params.append(v)

        insert_cols = ", ".join(columns)
        insert_vals = ", ".join(placeholders)
        update_set = ", ".join(set_clauses)

        sql = f"""
            INSERT INTO sf.live_trading_pool
                ({insert_cols})
            VALUES ({insert_vals})
            ON CONFLICT (ts_code) DO UPDATE SET
                {update_set}
        """
        cur.execute(sql, tuple(params))

    @staticmethod
    def _reduce_sell_position(cur: Any, ts_code: str, quantity: int, price: Decimal) -> None:
        cur.execute(
            """
            SELECT COALESCE(filled_shares, 0)::int AS quantity
            FROM sf.live_trading_pool
            WHERE ts_code = %s AND COALESCE(status, 'holding') = 'holding'
            FOR UPDATE
            """,
            (ts_code,),
        )
        row = cur.fetchone()
        current_qty = int(row["quantity"] if row else 0)
        remaining_qty = current_qty - quantity
        if remaining_qty <= 0:
            cur.execute("DELETE FROM sf.live_trading_pool WHERE ts_code = %s", (ts_code,))
            return
        cur.execute(
            """
            UPDATE sf.live_trading_pool
            SET filled_shares = %s,
                current_price = %s,
                updated_at = NOW(),
                status = 'holding'
            WHERE ts_code = %s
            """,
            (remaining_qty, price, ts_code),
        )
