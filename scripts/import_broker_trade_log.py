#!/usr/bin/env python3
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Iterable

import pdfplumber
import psycopg

DB_DSN = "postgresql://postgres:postgres@127.0.0.1:5432/supremeformless"
PDF_FILES = [
    Path("/Users/loyuruan/.hermes/tmp/对账单_2024-2025.pdf"),
    Path("/Users/loyuruan/.hermes/tmp/对账单_2025-2026.pdf"),
]
TARGET_TABLE = "public.broker_trade_log"
LINE_RE = re.compile(r"^\d{8}\s+")
DATE_FMT = "%Y%m%d"

CREATE_SQL = """
CREATE TABLE IF NOT EXISTS public.broker_trade_log (
    id SERIAL PRIMARY KEY,
    trade_date DATE NOT NULL,
    trade_type VARCHAR(50) NOT NULL,
    stock_code VARCHAR(20),
    stock_name VARCHAR(50),
    quantity INTEGER,
    price NUMERIC(12,4),
    total_amount NUMERIC(16,2),
    commission NUMERIC(10,2),
    stamp_tax NUMERIC(10,2),
    transfer_fee NUMERIC(10,2),
    balance NUMERIC(16,2),
    source VARCHAR(50) DEFAULT '东财信用账户',
    created_at TIMESTAMP DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_broker_trade_log_date ON public.broker_trade_log(trade_date);
CREATE INDEX IF NOT EXISTS idx_broker_trade_log_code ON public.broker_trade_log(stock_code);
"""

FETCH_EXISTING_KEYS_SQL = """
SELECT trade_date, COALESCE(stock_code, ''), trade_type,
       COALESCE(quantity, 0), COALESCE(price, 0), COALESCE(total_amount, 0)
FROM public.broker_trade_log
"""

INSERT_SQL = """
INSERT INTO public.broker_trade_log (
    trade_date, trade_type, stock_code, stock_name, quantity, price,
    total_amount, commission, stamp_tax, transfer_fee, balance, source
)
VALUES %s
"""

SUMMARY_SQL = """
SELECT COUNT(*) FROM public.broker_trade_log;
"""

YEAR_SQL = """
SELECT EXTRACT(YEAR FROM trade_date)::int AS year, COUNT(*)
FROM public.broker_trade_log
GROUP BY 1
ORDER BY 1;
"""

TOP_CODE_SQL = """
SELECT COALESCE(NULLIF(stock_code, ''), '(空)') AS stock_code, COUNT(*)
FROM public.broker_trade_log
GROUP BY 1
ORDER BY COUNT(*) DESC, 1
LIMIT 10;
"""

TOP_TYPE_SQL = """
SELECT trade_type, COUNT(*)
FROM public.broker_trade_log
GROUP BY 1
ORDER BY COUNT(*) DESC, 1;
"""


@dataclass(frozen=True)
class TradeRow:
    trade_date: datetime.date
    trade_type: str
    stock_code: str | None
    stock_name: str | None
    quantity: int
    price: Decimal
    total_amount: Decimal
    commission: Decimal
    stamp_tax: Decimal
    transfer_fee: Decimal
    balance: Decimal
    source: str = "东财信用账户"

    def dedupe_key(self) -> tuple[object, ...]:
        return (
            self.trade_date,
            self.stock_code or "",
            self.trade_type,
            self.quantity,
            self.price,
            self.total_amount,
        )

    def as_insert_tuple(self) -> tuple[object, ...]:
        return (
            self.trade_date,
            self.trade_type,
            self.stock_code,
            self.stock_name,
            self.quantity,
            self.price,
            self.total_amount,
            self.commission,
            self.stamp_tax,
            self.transfer_fee,
            self.balance,
            self.source,
        )


def parse_line(line: str) -> TradeRow:
    tokens = line.split()
    if len(tokens) == 11:
        (
            raw_date,
            trade_type,
            stock_code,
            stock_name,
            quantity,
            price,
            total_amount,
            commission,
            stamp_tax,
            transfer_fee,
            balance,
        ) = tokens
    elif len(tokens) == 9:
        (
            raw_date,
            trade_type,
            quantity,
            price,
            total_amount,
            commission,
            stamp_tax,
            transfer_fee,
            balance,
        ) = tokens
        stock_code = None
        stock_name = None
    else:
        raise ValueError(f"Unexpected token count {len(tokens)} for line: {line}")

    return TradeRow(
        trade_date=datetime.strptime(raw_date, DATE_FMT).date(),
        trade_type=trade_type,
        stock_code=stock_code,
        stock_name=stock_name,
        quantity=int(Decimal(quantity)),
        price=Decimal(price),
        total_amount=Decimal(total_amount),
        commission=Decimal(commission),
        stamp_tax=Decimal(stamp_tax),
        transfer_fee=Decimal(transfer_fee),
        balance=Decimal(balance),
    )


def iter_pdf_rows(pdf_path: Path) -> Iterable[TradeRow]:
    with pdfplumber.open(pdf_path) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            for line in text.splitlines():
                if not LINE_RE.match(line):
                    continue
                try:
                    yield parse_line(line)
                except Exception as exc:
                    raise RuntimeError(f"{pdf_path.name} page {page_number}: {line}") from exc


def ensure_target_table(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(CREATE_SQL)
    conn.commit()


def load_existing_keys(conn) -> set[tuple[object, ...]]:
    with conn.cursor() as cur:
        cur.execute(FETCH_EXISTING_KEYS_SQL)
        return set(cur.fetchall())


def insert_rows(conn, rows: list[TradeRow]) -> int:
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(INSERT_SQL, [row.as_insert_tuple() for row in rows])
    conn.commit()
    return len(rows)


def fetch_stats(conn) -> dict[str, object]:
    with conn.cursor() as cur:
        cur.execute(SUMMARY_SQL)
        total_rows = cur.fetchone()[0]

        cur.execute(YEAR_SQL)
        by_year = [{"year": year, "count": count} for year, count in cur.fetchall()]

        cur.execute(TOP_CODE_SQL)
        by_code_top10 = [{"stock_code": code, "count": count} for code, count in cur.fetchall()]

        cur.execute(TOP_TYPE_SQL)
        by_trade_type = [{"trade_type": trade_type, "count": count} for trade_type, count in cur.fetchall()]

    return {
        "total_rows": total_rows,
        "by_year": by_year,
        "by_code_top10": by_code_top10,
        "by_trade_type": by_trade_type,
    }


def main() -> None:
    raw_rows: list[TradeRow] = []
    per_file_counts: Counter[str] = Counter()
    for pdf in PDF_FILES:
        if not pdf.exists():
            raise FileNotFoundError(pdf)
        file_rows = list(iter_pdf_rows(pdf))
        raw_rows.extend(file_rows)
        per_file_counts[pdf.name] = len(file_rows)

    deduped_rows: list[TradeRow] = []
    seen: set[tuple[object, ...]] = set()
    for row in raw_rows:
        key = row.dedupe_key()
        if key in seen:
            continue
        seen.add(key)
        deduped_rows.append(row)

    with psycopg.connect(DB_DSN) as conn:
        ensure_target_table(conn)
        existing_keys = load_existing_keys(conn)
        new_rows = [row for row in deduped_rows if row.dedupe_key() not in existing_keys]
        inserted_count = insert_rows(conn, new_rows)
        stats = fetch_stats(conn)

    summary = {
        "target_table": TARGET_TABLE,
        "pdf_files": [str(path) for path in PDF_FILES],
        "parsed_rows_total": len(raw_rows),
        "parsed_rows_by_file": dict(per_file_counts),
        "deduped_rows_total": len(deduped_rows),
        "inserted_rows": inserted_count,
        "skipped_existing_rows": len(deduped_rows) - inserted_count,
        "stats": stats,
    }

    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
