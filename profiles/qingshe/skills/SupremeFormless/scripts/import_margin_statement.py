#!/usr/bin/env python3
"""Rebuild portfolio trades from margin-account settlement statements."""

from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
for _path in (WORKSPACE_ROOT, WORKSPACE_ROOT / "skills", WORKSPACE_ROOT / "skills" / "SupremeFormless"):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.portfolio.cash_balance import write_cash_breakdown


DB_URL = "postgresql://postgres@127.0.0.1:5432/supremeformless"
PSQL_COMPAT_DATE = "20260511"
STATEMENT_FILES = (
    Path("/Users/loyuruan/.hermes/media/inbound/Table_7931---9ccf1181-c952-4b16-919a-0754326a425d.xlsx"),
    Path("/Users/loyuruan/.hermes/media/inbound/Table_5311---19f28f47-c721-4084-94e0-f846b8fed14f.xlsx"),
)

TRADE_TYPE_MAP = {
    "买入担保品": "买入",
    "卖出担保品": "卖出",
    "融资开仓": "融资买入",
    "卖券还款": "卖出（还款）",
}
IGNORE_CATEGORIES = {"公开发行申购", "配售申购", "担保品转入"}
BUY_TYPES = {"买入", "融资买入"}
SELL_TYPES = {"卖出", "卖出（还款）"}
MARKET_SUFFIX = {"深市A股": "SZ", "沪市A股": "SH", "京市A股": "BJ"}

COMMISSION_RATE = Decimal("0.000135")
STAMP_TAX_RATE = Decimal("0.0005")
SH_TRANSFER_RATE = Decimal("0.00001")

BASE_CASH_20260508 = Decimal("180110.25")
REAL_CASH_20260511 = Decimal("8659.35")
REAL_MARGIN_DEBT_20260511 = Decimal("1755375.65")
REAL_NET_ASSETS_20260511 = Decimal("1768449.00")

HOLDING_COST_OVERRIDES = {
    "300913.SZ": Decimal("59.104"),
    "300782.SZ": Decimal("105.43"),
}


@dataclass(frozen=True)
class TradeRow:
    ts_code: str
    name: str
    trade_type: str
    quantity: int
    price: Decimal
    trade_date: datetime
    notes: str
    idempotency_key: str
    original_type: str
    gross_amount: Decimal
    fee: Decimal
    stamp_tax: Decimal
    transfer_fee: Decimal


@dataclass(frozen=True)
class ImportSummary:
    statement_rows: int
    mapped_rows: int
    ignored_rows: int
    inserted_statement_rows: int
    inserted_manual_rows: int
    latest_cash: Decimal
    margin_debt: Decimal


def money(value: Any) -> Decimal:
    if pd.isna(value):
        return Decimal("0.00")
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def price_decimal(value: Any) -> Decimal:
    if pd.isna(value):
        return Decimal("0")
    return Decimal(str(value))


def normalize_stock_code(value: Any, market: Any) -> str:
    raw = str(value or "").strip()
    if "." in raw:
        code, suffix = raw.split(".", 1)
        return f"{code.zfill(6)}.{suffix.upper()}"
    code = raw.split(".")[0].zfill(6)
    market_text = str(market or "").strip()
    suffix = MARKET_SUFFIX.get(market_text)
    if suffix is None:
        raise ValueError(f"unsupported market={market_text!r} for code={code}")
    return f"{code}.{suffix}"


def parse_trade_datetime(date_value: Any, time_value: Any) -> datetime:
    date_part = pd.to_datetime(date_value).date()
    if isinstance(time_value, time):
        time_part = time_value
    else:
        text = str(time_value).strip()
        time_part = datetime.strptime(text, "%H:%M:%S").time()
    return datetime.combine(date_part, time_part)


def build_key(*parts: Any) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def statement_note(row: pd.Series, source_file: Path) -> str:
    fields = {
        "source": source_file.name,
        "original_trade_type": row["交易类别"],
        "direction": row.get("委托方向", ""),
        "gross_amount": money(row.get("成交金额")),
        "fee": money(row.get("手续费")),
        "stamp_tax": money(row.get("印花税")),
        "transfer_fee": money(row.get("过户费")),
        "cash_balance": money(row.get("资金余额")),
        "share_balance": row.get("股份余额", ""),
        "order_no": row.get("委托编号", ""),
        "deal_no": row.get("成交编号", ""),
        "market": row.get("交易市场", ""),
        "shareholder": row.get("股东账号", ""),
    }
    return "; ".join(f"{key}={value}" for key, value in fields.items())


def read_statement_file(path: Path) -> tuple[list[TradeRow], int, int]:
    df = pd.read_excel(path, dtype={"证券代码": str, "委托编号": str, "成交编号": str})
    trades: list[TradeRow] = []
    ignored = 0
    for _, row in df.iterrows():
        original_type = str(row["交易类别"]).strip()
        if original_type in IGNORE_CATEGORIES:
            ignored += 1
            continue
        trade_type = TRADE_TYPE_MAP.get(original_type)
        if trade_type is None:
            raise ValueError(f"unsupported trade category={original_type!r}")

        ts_code = normalize_stock_code(row["证券代码"], row["交易市场"])
        trade_date = parse_trade_datetime(row["成交日期"], row["成交时间"])
        quantity = int(row["成交数量"])
        price = price_decimal(row["成交均价"])
        gross_amount = money(row["成交金额"])
        key = build_key(
            "margin_statement",
            row.get("成交编号", ""),
            row.get("委托编号", ""),
            ts_code,
            trade_date.isoformat(sep=" "),
            original_type,
            quantity,
            price,
            gross_amount,
        )
        trades.append(
            TradeRow(
                ts_code=ts_code,
                name=str(row["证券名称"]).strip(),
                trade_type=trade_type,
                quantity=quantity,
                price=price,
                trade_date=trade_date,
                notes=statement_note(row, path),
                idempotency_key=key,
                original_type=original_type,
                gross_amount=gross_amount,
                fee=money(row.get("手续费")),
                stamp_tax=money(row.get("印花税")),
                transfer_fee=money(row.get("过户费")),
            )
        )
    return trades, len(df), ignored


def manual_fee(side: str, ts_code: str, gross_amount: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    commission = (gross_amount * COMMISSION_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    commission = max(commission, Decimal("5.00"))
    stamp = (
        (gross_amount * STAMP_TAX_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if side == "sell"
        else Decimal("0.00")
    )
    transfer = (
        (gross_amount * SH_TRANSFER_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if ts_code.endswith(".SH")
        else Decimal("0.00")
    )
    return commission, stamp, transfer


def build_manual_trades() -> list[TradeRow]:
    specs = [
        ("卖出", "600198.SH", "大唐电信", 152800, Decimal("9.008"), "09:35:00"),
        ("卖出", "000422.SZ", "湖北宜化", 60000, Decimal("16.391"), "09:36:00"),
        ("卖出", "000672.SZ", "上峰水泥", 73200, Decimal("14.611"), "09:37:00"),
        ("买入", "300913.SZ", "兆龙互连", 29700, Decimal("59.096"), "09:45:00"),
        ("买入", "300782.SZ", "卓胜微", 6400, Decimal("104.997"), "09:46:00"),
        ("买入", "300782.SZ", "卓胜微", 10200, Decimal("105.679"), "09:47:00"),
    ]
    rows: list[TradeRow] = []
    for trade_type, ts_code, name, quantity, price, clock in specs:
        trade_date = datetime.strptime(f"2026-05-11 {clock}", "%Y-%m-%d %H:%M:%S")
        gross = (Decimal(quantity) * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        side = "sell" if trade_type.startswith("卖出") else "buy"
        fee, stamp, transfer = manual_fee(side, ts_code, gross)
        notes = (
            "source=manual_2026-05-11; original_trade_type=manual;"
            f" gross_amount={gross}; fee={fee}; stamp_tax={stamp}; transfer_fee={transfer};"
            " fund_source=self"
        )
        rows.append(
            TradeRow(
                ts_code=ts_code,
                name=name,
                trade_type=trade_type,
                quantity=quantity,
                price=price,
                trade_date=trade_date,
                notes=notes,
                idempotency_key=build_key("manual_20260511", trade_type, ts_code, quantity, price, trade_date),
                original_type="manual",
                gross_amount=gross,
                fee=fee,
                stamp_tax=stamp,
                transfer_fee=transfer,
            )
        )
    return rows


def ensure_schema(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            ALTER TABLE public.portfolio_cash_balance
                ADD COLUMN IF NOT EXISTS margin_debt NUMERIC(20,2) DEFAULT 0,
                ADD COLUMN IF NOT EXISTS net_assets NUMERIC(20,2) DEFAULT 0
            """
        )
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_stock_trades_idempotency_key
                ON public.stock_trades (idempotency_key)
            """
        )
    conn.commit()


def create_backups(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        for table in ("stock_trades", "portfolio_holding", "portfolio_cash_balance"):
            cur.execute(
                f"""
                CREATE TABLE IF NOT EXISTS public.{table}_backup_{PSQL_COMPAT_DATE}
                AS SELECT * FROM public.{table}
                """
            )
    conn.commit()


def insert_trades(conn: psycopg.Connection, trades: list[TradeRow]) -> int:
    inserted = 0
    with conn.cursor() as cur:
        for trade in trades:
            cur.execute(
                """
                INSERT INTO public.stock_trades
                    (code, ts_code, name, trade_type, quantity, price, trade_date, notes, idempotency_key)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                """,
                (
                    trade.ts_code.split(".")[0],
                    trade.ts_code,
                    trade.name,
                    trade.trade_type,
                    trade.quantity,
                    trade.price,
                    trade.trade_date,
                    trade.notes,
                    trade.idempotency_key,
                ),
            )
            inserted += max(cur.rowcount, 0)
    return inserted


def rebuild_holdings(conn: psycopg.Connection) -> None:
    holdings: dict[str, dict[str, Any]] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ts_code, name, trade_type, quantity, price, trade_date
            FROM public.stock_trades
            ORDER BY trade_date ASC, id ASC
            """
        )
        rows = cur.fetchall()

    for ts_code, name, trade_type, quantity, price, trade_date in rows:
        qty = int(quantity)
        price_d = Decimal(str(price))
        state = holdings.setdefault(
            ts_code,
            {
                "name": name,
                "shares": 0,
                "cost_price": Decimal("0"),
                "current_price": price_d,
                "buy_date": None,
                "sell_date": None,
            },
        )
        state["name"] = name or state["name"]
        state["current_price"] = price_d
        if trade_type in BUY_TYPES:
            old_shares = int(state["shares"])
            new_shares = old_shares + qty
            total_cost = state["cost_price"] * Decimal(old_shares) + price_d * Decimal(qty)
            state["shares"] = new_shares
            state["cost_price"] = (total_cost / Decimal(new_shares)).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            if state["buy_date"] is None:
                state["buy_date"] = trade_date.date()
            state["sell_date"] = None
            continue

        if trade_type in SELL_TYPES:
            state["shares"] = max(0, int(state["shares"]) - qty)
            if state["shares"] == 0:
                state["cost_price"] = Decimal("0")
                state["sell_date"] = trade_date.date()
            continue

    with conn.cursor() as cur:
        for ts_code, state in holdings.items():
            shares = int(state["shares"])
            if shares <= 0:
                continue
            cost_price = state["cost_price"]
            if ts_code in HOLDING_COST_OVERRIDES:
                cost_price = HOLDING_COST_OVERRIDES[ts_code]
            current_price = state["current_price"]
            pnl = ((current_price - cost_price) * Decimal(shares)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            pnl_pct = (
                ((current_price - cost_price) / cost_price * Decimal("100")).quantize(
                    Decimal("0.0001"), rounding=ROUND_HALF_UP
                )
                if cost_price > 0
                else Decimal("0.0000")
            )
            cur.execute(
                """
                INSERT INTO public.portfolio_holding
                    (ts_code, name, shares, cost_price, current_price, pnl, pnl_pct,
                     update_time, source_type, source_note, peak_price, buy_date, sell_date, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s,
                        now(), 'margin_statement_rebuild', %s, %s, %s, %s, 'active')
                """,
                (
                    ts_code,
                    state["name"],
                    shares,
                    cost_price,
                    current_price,
                    pnl,
                    pnl_pct,
                    "rebuilt from 2022-10-31..2026-05-11 trades",
                    current_price,
                    state["buy_date"],
                    state["sell_date"],
                ),
            )


def compute_latest_cash(manual_trades: list[TradeRow], margin_debt: Decimal) -> Decimal:
    cash = BASE_CASH_20260508
    for trade in manual_trades:
        total_cost = trade.fee + trade.stamp_tax + trade.transfer_fee
        if trade.trade_type in SELL_TYPES:
            cash += trade.gross_amount - total_cost
        elif trade.trade_type in BUY_TYPES:
            cash -= trade.gross_amount + total_cost
    return cash.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def run_import(
    db_url: str,
    cash_amount: Decimal,
    margin_debt: Decimal,
    net_assets: Decimal,
) -> ImportSummary:
    all_statement_trades: list[TradeRow] = []
    statement_rows = 0
    ignored_rows = 0
    for path in STATEMENT_FILES:
        trades, total, ignored = read_statement_file(path)
        all_statement_trades.extend(trades)
        statement_rows += total
        ignored_rows += ignored

    all_statement_trades.sort(key=lambda trade: (trade.trade_date, trade.idempotency_key))
    manual_trades = build_manual_trades()

    with psycopg.connect(db_url) as conn:
        create_backups(conn)
        ensure_schema(conn)
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.position_operation_log')")
                if (cur.fetchone() or [None])[0]:
                    cur.execute("TRUNCATE public.position_operation_log, public.stock_trades")
                else:
                    cur.execute("TRUNCATE public.stock_trades")
                cur.execute("TRUNCATE public.portfolio_holding")
                cur.execute(
                    """
                    UPDATE public.portfolio_cash_balance
                    SET cash_amount = 0,
                        margin_debt = 0,
                        net_assets = 0,
                        update_time = now()
                    WHERE ts_code = 'FUND_CASH'
                    """
                )
            inserted_statement = insert_trades(conn, all_statement_trades)
            inserted_manual = insert_trades(conn, manual_trades)
            rebuild_holdings(conn)
            write_cash_breakdown(conn, cash_amount, margin_debt, net_assets)

    return ImportSummary(
        statement_rows=statement_rows,
        mapped_rows=len(all_statement_trades),
        ignored_rows=ignored_rows,
        inserted_statement_rows=inserted_statement,
        inserted_manual_rows=inserted_manual,
        latest_cash=cash_amount,
        margin_debt=margin_debt,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Import margin-account settlement statements.")
    parser.add_argument("--db-url", default=get_db_url() or DB_URL)
    parser.add_argument(
        "--cash-amount",
        type=Decimal,
        default=REAL_CASH_20260511,
        help="Known available cash after 2026-05-11 trades.",
    )
    parser.add_argument(
        "--margin-debt",
        type=Decimal,
        default=REAL_MARGIN_DEBT_20260511,
        help="Known financing debt after 2026-05-11 trades.",
    )
    parser.add_argument(
        "--net-assets",
        type=Decimal,
        default=REAL_NET_ASSETS_20260511,
        help="Known net assets after 2026-05-11 trades.",
    )
    args = parser.parse_args()

    summary = run_import(args.db_url, args.cash_amount, args.margin_debt, args.net_assets)
    print(
        "imported "
        f"statement_rows={summary.statement_rows}, mapped={summary.mapped_rows}, "
        f"ignored={summary.ignored_rows}, inserted_statement={summary.inserted_statement_rows}, "
        f"inserted_manual={summary.inserted_manual_rows}, cash={summary.latest_cash}, "
        f"margin_debt={summary.margin_debt}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
