from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_router():
    path = Path(__file__).resolve().parents[1] / "scripts" / "keyword_action_router.py"
    spec = importlib.util.spec_from_file_location("keyword_action_router", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


router = _load_router()


def test_stock_analysis_extracts_payload_after_keyword():
    result = router.match_keywords("帮我分析个股：宁德时代")

    assert result["matched"] is True
    assert result["action"] == "stock_analysis"
    assert result["missing_fields"] == []
    assert result["fields"]["stock_code"] == "宁德时代"
    assert "宁德时代" in result["resolved_script"]
    assert "<股票代码>" not in result["resolved_script"]


def test_stock_analysis_without_payload_still_requires_clarification():
    result = router.match_keywords("分析个股")

    assert result["matched"] is True
    assert result["action"] == "stock_analysis"
    assert result["missing_fields"] == ["stock_code"]


def test_trade_record_extracts_payload_after_keyword():
    result = router.match_keywords("持仓操作：买入 宁德时代 100股 210.5")

    assert result["matched"] is True
    assert result["action"] == "traderecord"
    assert result["fields"]["trade_record"] == "买入 宁德时代 100股 210.5"
    assert result["fields"]["action"] == "buy"
    assert result["fields"]["shares"] == "100"
    assert result["fields"]["price"] == "210.5"


def test_trade_record_parses_natural_sell_without_prefix():
    result = router.match_keywords("15.3 卖出 领益智造 21500股")

    assert result["matched"] is True
    assert result["action"] == "traderecord"
    assert result["missing_fields"] == []
    assert result["fields"]["ts_code"] == "002600.SZ"
    assert result["fields"]["name"] == "领益智造"
    assert result["fields"]["action"] == "sell"
    assert result["fields"]["shares"] == "21500"
    assert result["fields"]["price"] == "15.3"
    assert "--ts-code 002600.SZ" in result["resolved_script"]
    assert "--action sell" in result["resolved_script"]


def test_trade_record_parses_natural_buy_with_explicit_price():
    result = router.match_keywords("买入 领益智造 89700股 价格15")

    assert result["matched"] is True
    assert result["action"] == "traderecord"
    assert result["missing_fields"] == []
    assert result["fields"]["ts_code"] == "002600.SZ"
    assert result["fields"]["action"] == "buy"
    assert result["fields"]["shares"] == "89700"
    assert result["fields"]["price"] == "15"
