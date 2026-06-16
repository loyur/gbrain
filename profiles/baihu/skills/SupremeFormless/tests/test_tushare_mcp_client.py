from __future__ import annotations

from skills.SupremeFormless.data.tushare_mcp_client import _normalize_mcp_arguments


def test_normalize_mcp_arguments_keeps_ts_code_string():
    assert _normalize_mcp_arguments({"ts_code": "600000.SH"})["ts_code"] == "600000.SH"


def test_normalize_mcp_arguments_converts_numeric_ts_code_to_string():
    assert _normalize_mcp_arguments({"ts_code": 600000})["ts_code"] == "600000"


def test_normalize_mcp_arguments_converts_ts_code_sequence_to_comma_string():
    assert _normalize_mcp_arguments({"ts_code": ["000001.SZ", 600000, " "]})["ts_code"] == "000001.SZ,600000"
