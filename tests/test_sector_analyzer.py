from __future__ import annotations

from skills.SupremeFormless.sector.models import SectorDailySnapshot, SectorDataset, SectorIdentity
from skills.SupremeFormless.sector.sector_analyzer import SectorAnalyzer


def _dataset(name: str, code: str, closes: list[float], net_amounts: list[float], topic: dict[str, float]) -> SectorDataset:
    daily = []
    for idx, close in enumerate(closes, start=1):
        previous = closes[idx - 2] if idx > 1 else close
        pct_change = (close - previous) / previous * 100 if previous else 0
        daily.append(
            SectorDailySnapshot(
                trade_date=f"202605{idx:02d}",
                close=close,
                pct_change=pct_change,
                net_amount=net_amounts[idx - 1],
                net_amount_rate=3.0 if net_amounts[idx - 1] > 0 else -3.0,
                buy_elg_amount=80.0 if net_amounts[idx - 1] > 0 else -80.0,
                buy_lg_amount=60.0 if net_amounts[idx - 1] > 0 else -60.0,
                buy_md_amount=30.0,
                buy_sm_amount=20.0,
            )
        )
    return SectorDataset(
        identity=SectorIdentity(code=code, name=name, content_type="概念"),
        trade_date=daily[-1].trade_date,
        daily=daily,
        topic=topic,
    )


def test_sector_analyzer_recommends_high_score_with_normal_moneyflow():
    strong = _dataset(
        "AI算力",
        "BK1001",
        [100 + idx for idx in range(70)],
        [1000.0] * 70,
        {"hot": 90.0, "strength": 85.0, "z_t_num": 4.0, "news_heat": 3.0},
    )
    weak = _dataset(
        "弱势题材",
        "BK1002",
        [170 - idx for idx in range(70)],
        [-1000.0] * 70,
        {"hot": 10.0, "strength": 10.0, "z_t_num": 0.0, "news_heat": 0.0},
    )

    recommendation = SectorAnalyzer().recommend([strong, weak], trade_date="20260515")

    assert [item.identity.name for item in recommendation.top] == ["AI算力"]
    assert [item.identity.name for item in recommendation.avoid] == ["弱势题材"]
    assert recommendation.top[0].total_score >= 70
    assert recommendation.avoid[0].consecutive_outflow_days >= 3
    assert "板块题材评分仅作辅助决策" in recommendation.disclaimer


def test_sector_analyzer_keeps_high_score_out_when_moneyflow_abnormal():
    overheated = _dataset(
        "冲高回落",
        "BK1003",
        [100 + idx for idx in range(70)],
        [1000.0] * 66 + [-1000.0] * 4,
        {"hot": 95.0, "strength": 90.0, "z_t_num": 5.0, "news_heat": 4.0},
    )

    recommendation = SectorAnalyzer().recommend([overheated], trade_date="20260515")

    assert recommendation.top == []
    assert recommendation.avoid == []
    assert SectorAnalyzer().score(overheated).moneyflow_normal is False


def test_sector_analyzer_avoid_low_score_outflow_breakdown():
    """综合分低 + 资金持续流出 + 技术破位 → 规避列表."""
    broken = _dataset(
        "破位板块",
        "BK2001",
        [150 - idx * 0.5 for idx in range(70)],  # 持续下跌
        [-800.0] * 70,  # 持续资金流出
        {"hot": 5.0, "strength": 5.0, "z_t_num": 0.0, "news_heat": 0.0},  # 极低题材分
    )

    recommendation = SectorAnalyzer().recommend([broken], trade_date="20260515")

    assert recommendation.top == []
    assert [item.identity.name for item in recommendation.avoid] == ["破位板块"]
    score = SectorAnalyzer().score(broken)
    assert score.consecutive_outflow_days >= 3  # 确认持续资金流出
    assert broken.daily[-1].close < broken.daily[0].close  # 确认下跌趋势
