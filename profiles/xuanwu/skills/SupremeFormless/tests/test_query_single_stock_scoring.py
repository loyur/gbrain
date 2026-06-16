from datetime import date
import sys
from types import SimpleNamespace

from skills.SupremeFormless.scripts.scoring import query_single_stock as qss

for module_name in [name for name in sys.modules if name == "scoring" or name.startswith("scoring.")]:
    sys.modules.pop(module_name, None)


def test_single_stock_three_dimension_uses_batch_historical_mode(monkeypatch):
    calls = []

    def fake_quick_score(stocks, workers, save_db, use_realtime):
        calls.append(
            {
                "stocks": stocks,
                "workers": workers,
                "save_db": save_db,
                "use_realtime": use_realtime,
            }
        )
        return [
            SimpleNamespace(
                ts_code="000001.SZ",
                name="Ping An Bank",
                tech_score=60.0,
                news_score=50.0,
                data_score=55.0,
                fund_score=58.0,
                total_score=58.7,
                scored_at="20260514",
                error=None,
                used_realtime_quote=False,
                realtime_quote_time=None,
                realtime_dimensions=None,
                historical_dimensions=["tech", "fund", "data"],
            )
        ]

    monkeypatch.setattr(qss, "sf_quick_score", fake_quick_score)

    result = qss._sf_three_dimension_score("000001.SZ", "Ping An Bank", None, None, [])

    assert calls == [
        {
            "stocks": ["000001.SZ"],
            "workers": 1,
            "save_db": False,
            "use_realtime": False,
        }
    ]
    assert result["total_score"] == 58.7
    assert result["used_realtime_quote"] is False


def test_single_stock_pnl_uses_final_pnl_score_module(monkeypatch):
    conn = object()
    closed = []
    calls = []

    def fake_calc_pnl_score(ts_code, trade_date, conn):
        calls.append({"ts_code": ts_code, "trade_date": trade_date, "conn": conn})
        return 63.2, "swing_profit", {"trade_date": "20260514", "score": 63.2}

    monkeypatch.setattr(qss, "get_pnl_conn", lambda: conn)
    monkeypatch.setattr(qss, "put_pnl_conn", lambda value: closed.append(value))
    monkeypatch.setattr(qss, "calc_pnl_score", fake_calc_pnl_score)

    result = qss.fetch_pnl_info(None, "300913.SZ", None, date(2026, 5, 14))

    assert calls == [{"ts_code": "300913.SZ", "trade_date": "20260514", "conn": conn}]
    assert closed == [conn]
    assert result["score"] == 63.2
    assert result["label"] == "swing_profit"
    assert result["source"] == "sf.pnl_score.calc_pnl_score"
