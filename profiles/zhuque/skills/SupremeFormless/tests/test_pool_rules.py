from __future__ import annotations

from skills.SupremeFormless.scoring.pool_rules import (
    classify_recommend_pool_action,
    recommend_pool_low_score_hits,
)


def test_recommend_pool_audit_keeps_single_total_miss():
    hits = recommend_pool_low_score_hits(
        total_score=64.8,
        trending_score=80.3,
        pnl_score=94.5,
    )
    action, reason = classify_recommend_pool_action(
        total_score=64.8,
        trending_score=80.3,
        pnl_score=94.5,
    )

    assert hits["hit_count"] == 1
    assert hits["total_hit"] is True
    assert hits["trend_hit"] is False
    assert hits["pnl_hit"] is False
    assert "total_only_cleanup" not in hits
    assert hits["demote"] is False
    assert hits["reason"] == "four_dim"
    assert action == "watch"
    assert reason == "four_dim"


def test_recommend_pool_audit_demotes_two_low_dimensions():
    hits = recommend_pool_low_score_hits(
        total_score=50,
        trending_score=50,
        pnl_score=94.5,
    )

    assert hits["hit_count"] == 2
    assert hits["total_hit"] is True
    assert hits["trend_hit"] is True
    assert hits["pnl_hit"] is False
    assert hits["demote"] is True
    assert hits["reason"] == "both"


def test_recommend_pool_audit_demotes_three_low_dimensions():
    hits = recommend_pool_low_score_hits(
        total_score=50,
        trending_score=50,
        pnl_score=50,
    )

    assert hits["hit_count"] == 3
    assert hits["total_hit"] is True
    assert hits["trend_hit"] is True
    assert hits["pnl_hit"] is True
    assert hits["demote"] is True
    assert hits["reason"] == "both"
