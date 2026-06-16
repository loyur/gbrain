from __future__ import annotations

import sys
import types
from pathlib import Path


WORKSPACE = Path(__file__).resolve().parents[3]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

if "psycopg" not in sys.modules:
    psycopg_stub = types.ModuleType("psycopg")
    psycopg_stub.Connection = object
    psycopg_rows_stub = types.ModuleType("psycopg.rows")
    psycopg_rows_stub.dict_row = object()
    sys.modules["psycopg"] = psycopg_stub
    sys.modules["psycopg.rows"] = psycopg_rows_stub

from skills.SupremeFormless.qmt.qmt_snapshot import calculate_cash_from_trade_records


class _FakeCursor:
    def __init__(self, rows: list[dict[str, object]], sqls: list[str]) -> None:
        self.rows = rows
        self.sqls = sqls

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str) -> None:
        self.sqls.append(sql)

    def fetchone(self) -> dict[str, object]:
        return self.rows.pop(0)


class _FakeConnection:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows
        self.sqls: list[str] = []

    def cursor(self, **kwargs: object) -> _FakeCursor:
        return _FakeCursor(self.rows, self.sqls)


def test_calculate_cash_from_trade_records_uses_only_trade_records() -> None:
    conn = _FakeConnection(
        [
            {"table_name": "sf.trade_records"},
            {"cash_delta": 1250.5},
        ]
    )

    cash = calculate_cash_from_trade_records(conn, initial_cash=10000)

    assert cash == 11250.5
    executed_sql = "\n".join(conn.sqls)
    assert "sf.trade_records" in executed_sql
    assert ("trading_pool_" + "cash_balance") not in executed_sql


def test_calculate_cash_from_trade_records_falls_back_to_initial_cash() -> None:
    conn = _FakeConnection([{"table_name": None}])

    assert calculate_cash_from_trade_records(conn, initial_cash=8000) == 8000
