from __future__ import annotations

from typing import Any


def build_buy_checklist(
    ts_code: str,
    price: float | None,
    bias_pct: float = 0.0,
    total_score: float | None = None,
    total_position: float = 0.0,
    risk_level: str = 'medium',
    news_count: int = 0,
    sentiment: str = 'neutral',
) -> dict:
    """Build a buy checklist for a stock before trading."""
    checks: list[dict[str, Any]] = []

    def add_check(check_name: str, passed: bool, reason: str) -> None:
        checks.append({'check_name': check_name, 'passed': passed, 'reason': reason})

    valid_price = price is not None and float(price) > 0
    add_check('price_available', valid_price, '价格有效' if valid_price else '价格缺失或异常')

    bias_ok = abs(float(bias_pct or 0.0)) <= 5.0
    add_check('bias_control', bias_ok, f'乖离率 {float(bias_pct or 0.0):.2f}%')

    score_value = float(total_score) if total_score is not None else None
    score_ok = score_value is not None and score_value >= 55.0
    add_check('score_threshold', score_ok, '评分达到跟踪阈值' if score_ok else '评分偏弱或缺失')

    position_ok = float(total_position or 0.0) < 85.0
    add_check('position_limit', position_ok, f'总仓位 {float(total_position or 0.0):.1f}%')

    normalized_risk = str(risk_level or 'medium').lower()
    risk_ok = normalized_risk in {'low', 'medium'}
    add_check('risk_level', risk_ok, f'风险等级 {normalized_risk}')

    sentiment_value = str(sentiment or 'neutral').lower()
    sentiment_ok = sentiment_value != 'negative'
    add_check('news_sentiment', sentiment_ok, f'情绪 {sentiment_value}，新闻数 {int(news_count or 0)}')

    pass_count = sum(1 for check in checks if check['passed'])
    fail_count = len(checks) - pass_count

    if not valid_price or fail_count >= 3:
        conclusion = 'skip'
    elif fail_count == 2:
        conclusion = 'hold'
    elif fail_count == 1 and normalized_risk == 'medium':
        conclusion = 'hold'
    else:
        conclusion = 'buy'

    metrics = {
        'bias_pct': {'value': float(bias_pct or 0.0), 'passed': bias_ok},
        'total_score': {'value': score_value, 'passed': score_ok},
        'total_position': {'value': float(total_position or 0.0), 'passed': position_ok},
        'risk_level': {'value': normalized_risk, 'passed': risk_ok},
        'news_count': {'value': int(news_count or 0), 'passed': sentiment_ok},
    }

    return {
        'conclusion': conclusion,
        'metrics': metrics,
        'checks': checks,
    }
