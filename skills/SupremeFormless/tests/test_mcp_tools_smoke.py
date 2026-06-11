from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[3]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from skills.SupremeFormless.mcp import MCPContext, call_tool, list_tools


class _Description:
    def __init__(self, name: str) -> None:
        self.name = name


class _FakeCursor:
    def __init__(self, capture: dict[str, object]) -> None:
        self.capture = capture
        self.description: list[_Description] = []
        self._rows: list[dict[str, int]] = []

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[object, ...] = ()) -> None:
        self.capture.setdefault("executed_sqls", []).append(sql)
        self.capture["last_sql"] = sql
        self.capture["last_params"] = params
        if sql.startswith("SELECT * FROM ("):
            limit = int(params[-1])
            self.description = [_Description("id")]
            self._rows = [{"id": index} for index in range(limit)]

    def fetchall(self) -> list[dict[str, int]]:
        return self._rows


class _FakeConnection:
    def __init__(self, capture: dict[str, object]) -> None:
        self.capture = capture

    def __enter__(self) -> "_FakeConnection":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.capture)


def test_mcp_registry_contains_p0_tools():
    names = {tool["name"] for tool in list_tools()}
    assert {
        "research.report.search",
        "research.report.fetch",
        "db.query",
        "portfolio.position.get",
        "qmt.cash.get",
        "market.quote.get",
    }.issubset(names)


def test_mcp_tools_are_callable_with_injected_readonly_sources():
    report_row = {
        "msg_id": "emr:test",
        "source": "eastmoney_report",
        "title": "Test Report",
        "content": "A long enough report body for smoke testing.",
        "pub_date": datetime(2026, 5, 19),
        "fetched_at": datetime(2026, 5, 19, 18, 0),
        "stock_codes": ["000001.SZ"],
        "category": "research_report",
        "url": "https://example.invalid/report",
        "source_url": "https://example.invalid/report",
        "extended_fields": {"crawler": "eastmoney_report"},
    }

    ctx = MCPContext(
        research_search_provider=lambda payload: [report_row],
        research_fetch_provider=lambda doc_id: report_row if doc_id == "emr:test" else None,
        qmt_position_provider=lambda source, status, limit: [
            {
                "ts_code": "000001.SZ",
                "name": "Ping An Bank",
                "shares": 100,
                "cost_price": 10.0,
                "current_price": 11.2,
                "updated_at": "2026-05-19T18:00:00+08:00",
            }
        ],
        qmt_cash_provider=lambda source: 12345.67,
    )

    search = call_tool("research.report.search", {"query": "Test", "limit": 1}, ctx)
    assert search["data"][0]["doc_id"] == "emr:test"
    assert search["data"][0]["provenance"]["crawler"] == "eastmoney_report"

    fetch = call_tool("research.report.fetch", {"doc_id": "emr:test"}, ctx)
    assert fetch["data"][0]["content"].startswith("A long enough")

    positions = call_tool("portfolio.position.get", {"limit": 1}, ctx)
    assert positions["data"][0]["ts_code"] == "000001.SZ"

    quotes = call_tool("market.quote.get", {"symbols": ["000001.SZ"]}, ctx)
    assert quotes["data"][0]["price"] == 11.2

    cash = call_tool("qmt.cash.get", {}, ctx)
    assert cash["data"]["cash"] == 12345.67


def test_db_query_rejects_non_readonly_sql_before_connection():
    response = call_tool("db.query", {"sql": "DELETE FROM news_data"})
    assert response["error"]["code"] == "INVALID_ARGUMENT"


def test_db_query_rejects_non_whitelisted_comma_table_before_connection():
    response = call_tool("db.query", {"sql": "SELECT * FROM public.news_data, pg_user LIMIT 1"})
    assert response["error"]["code"] == "PERMISSION_DENIED"
    assert "pg_user" in response["error"]["message"]


def test_db_query_rejects_cross_schema_whitelist_bypass_before_connection():
    response = call_tool("db.query", {"sql": "SELECT * FROM attacker.news_data"})
    assert response["error"]["code"] == "PERMISSION_DENIED"
    assert "attacker.news_data" in response["error"]["message"]


def test_db_query_allows_unqualified_table_only_as_public_schema():
    capture: dict[str, object] = {}
    ctx = MCPContext(db_connect=lambda: _FakeConnection(capture))

    response = call_tool("db.query", {"sql": "SELECT id FROM news_data LIMIT 1", "limit": 1}, ctx)

    assert "error" not in response
    assert response["data"]["tables"] == ["news_data"]
    assert response["data"]["row_count"] == 1


def test_db_query_env_whitelist_unqualified_names_are_public_only():
    previous = os.environ.get("MCP_DB_WHITELIST_TABLES")
    os.environ["MCP_DB_WHITELIST_TABLES"] = "news_data"
    try:
        response = call_tool("db.query", {"sql": "SELECT * FROM attacker.news_data"})
    finally:
        if previous is None:
            os.environ.pop("MCP_DB_WHITELIST_TABLES", None)
        else:
            os.environ["MCP_DB_WHITELIST_TABLES"] = previous

    assert response["error"]["code"] == "PERMISSION_DENIED"


def test_db_query_wraps_existing_large_limit_with_outer_cap():
    capture: dict[str, object] = {}
    ctx = MCPContext(db_connect=lambda: _FakeConnection(capture))

    response = call_tool("db.query", {"sql": "SELECT id FROM public.news_data LIMIT 999999", "limit": 500}, ctx)

    assert "error" not in response
    assert response["data"]["row_count"] == 500
    assert str(capture["last_sql"]).startswith("SELECT * FROM (SELECT id FROM public.news_data LIMIT 999999)")
    assert capture["last_params"] == (500,)
    assert "SET LOCAL statement_timeout = 5000" in capture["executed_sqls"]


def test_schema_validation_rejects_invalid_enum_source():
    response = call_tool("qmt.cash.get", {"source": "invalid_source"})
    assert response["error"]["code"] == "INVALID_ARGUMENT"


if __name__ == "__main__":
    test_mcp_registry_contains_p0_tools()
    test_mcp_tools_are_callable_with_injected_readonly_sources()
    test_db_query_rejects_non_readonly_sql_before_connection()
    test_db_query_rejects_non_whitelisted_comma_table_before_connection()
    test_db_query_rejects_cross_schema_whitelist_bypass_before_connection()
    test_db_query_allows_unqualified_table_only_as_public_schema()
    test_db_query_env_whitelist_unqualified_names_are_public_only()
    test_db_query_wraps_existing_large_limit_with_outer_cap()
    test_schema_validation_rejects_invalid_enum_source()
    print("mcp smoke ok")
