from datetime import date
import sys
from types import SimpleNamespace

import pytest

from skills.SupremeFormless.scripts.scoring import query_single_stock as qss


@pytest.fixture(autouse=True)
def _isolate_scoring_module():
    """每个测试后清理 scoring.* 模块缓存，避免污染其他测试文件的 monkeypatch 目标解析。

    原先在模块顶层 sys.modules.pop 会在 collect 阶段执行，破坏跨文件测试隔离。
    """
    yield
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

    # 无历史基准时退回不拉伸，保留原始 total_score
    monkeypatch.setattr(qss, "sf_quick_score", fake_quick_score)
    monkeypatch.setattr(qss, "_fetch_total_score_baseline", lambda: (None, None))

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
    assert result["total_score_stretched"] is False
    assert result["raw_total_score"] == 58.7
    assert result["used_realtime_quote"] is False


def test_single_stock_three_dimension_stretches_with_historical_baseline(monkeypatch):
    """有历史基准时，单股 total 经 z-score 拉伸，与批量入库语义对齐。"""

    def fake_quick_score(stocks, workers, save_db, use_realtime):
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
    # mean=55, std=8：58.7 的 z=(58.7-55)/8=0.4625 → 0.4625/3*40+50=56.17
    monkeypatch.setattr(qss, "_fetch_total_score_baseline", lambda: (55.0, 8.0))

    result = qss._sf_three_dimension_score("000001.SZ", "Ping An Bank", None, None, [])

    assert result["total_score_stretched"] is True
    assert result["raw_total_score"] == 58.7
    assert result["total_score"] == round(0.4625 / 3.0 * 40.0 + 50.0, 2)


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
