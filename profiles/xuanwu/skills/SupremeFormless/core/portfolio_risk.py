from __future__ import annotations

from collections import Counter
from typing import Any

import psycopg

from skills.SupremeFormless.core.settings import get_db_url


DEFAULT_RULE_CONFIG = {
    'max_single_position_pct': 25.0,
    'portfolio_max_drawdown_pct': -8.0,
    'min_sector_diversity': 3,
}


def _default_summary() -> dict[str, Any]:
    return {
        'holding_count': 0,
        'total_market_value': 0.0,
        'total_cost_value': 0.0,
        'portfolio_drawdown_pct': 0.0,
        'max_drawdown_breached': False,
        'concentration_risk': False,
        'sector_diversity_score': 0.0,
    }


def evaluate_portfolio_risk(candidate_stocks: list[tuple[str, str]]) -> dict:
    """Evaluate portfolio risk for a list of ``(ts_code, name)`` items."""
    cleaned = [(str(code).strip(), str(name or code).strip()) for code, name in candidate_stocks if str(code or '').strip()]
    if not cleaned:
        return {
            'portfolio_summary': _default_summary(),
            'rule_config': dict(DEFAULT_RULE_CONFIG),
            'individual_risks': [],
            'overall_risk_level': 'low',
            'single_position_breaches': [],
            'topic_breaches': [],
            'event_day_blocks': [],
        }

    code_name_map = {code: name for code, name in cleaned}
    ts_codes = list(code_name_map.keys())

    holdings: dict[str, dict[str, Any]] = {}
    sector_map: dict[str, str] = {}

    try:
        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT ts_code, name, shares, cost_price, current_price
                    FROM public.portfolio_holding
                    WHERE ts_code = ANY(%s)
                      AND COALESCE(status, 'active') = 'active'
                      AND COALESCE(shares, 0) > 0
                    """,
                    (ts_codes,),
                )
                for ts_code, name, shares, cost_price, current_price in cur.fetchall():
                    shares_num = int(shares or 0)
                    cp = float(cost_price or 0)
                    mp = float(current_price or 0)
                    holdings[str(ts_code)] = {
                        'name': name or code_name_map.get(str(ts_code), str(ts_code)),
                        'shares': shares_num,
                        'cost_price': cp,
                        'current_price': mp,
                        'market_value': mp * shares_num,
                        'cost_value': cp * shares_num,
                    }

                cur.execute(
                    """
                    SELECT DISTINCT ON (ts_code) ts_code, industry
                    FROM public.stock_basic
                    WHERE ts_code = ANY(%s)
                    ORDER BY ts_code, list_date DESC NULLS LAST
                    """,
                    (ts_codes,),
                )
                for ts_code, industry in cur.fetchall():
                    sector_map[str(ts_code)] = str(industry or 'Unknown')
    except Exception as e:
        logger.error("加载持仓风险失败: %s", e, exc_info=True)
        holdings = {}
        sector_map = {}

    evaluated_rows: list[dict[str, Any]] = []
    for ts_code in ts_codes:
        row = holdings.get(ts_code)
        if row is None:
            row = {
                'name': code_name_map.get(ts_code, ts_code),
                'shares': 0,
                'cost_price': 0.0,
                'current_price': 0.0,
                'market_value': 0.0,
                'cost_value': 0.0,
            }
        row['ts_code'] = ts_code
        row['sector'] = sector_map.get(ts_code, 'Unknown')
        evaluated_rows.append(row)

    total_market_value = sum(item['market_value'] for item in evaluated_rows)
    total_cost_value = sum(item['cost_value'] for item in evaluated_rows)
    drawdown_pct = ((total_market_value / total_cost_value - 1.0) * 100.0) if total_cost_value > 0 else 0.0

    single_breaches: list[dict[str, Any]] = []
    individual_risks: list[dict[str, Any]] = []

    sectors = [item['sector'] for item in evaluated_rows if item['sector'] and item['market_value'] > 0]
    unique_sector_count = len(set(sectors))
    sector_diversity_score = float(unique_sector_count)

    for item in evaluated_rows:
        ts_code = item['ts_code']
        weight_pct = (item['market_value'] / total_market_value * 100.0) if total_market_value > 0 else 0.0
        pnl_pct = ((item['market_value'] / item['cost_value'] - 1.0) * 100.0) if item['cost_value'] > 0 else 0.0

        score = 0
        reasons: list[str] = []

        if weight_pct > DEFAULT_RULE_CONFIG['max_single_position_pct']:
            score += 45
            reasons.append(f'持仓占比 {weight_pct:.1f}% 超过单票阈值 {DEFAULT_RULE_CONFIG["max_single_position_pct"]:.1f}%')
            single_breaches.append({'ts_code': ts_code, 'name': item['name'], 'weight_pct': round(weight_pct, 2)})

        if pnl_pct <= -8.0:
            score += 35
            reasons.append(f'个股浮动回撤 {pnl_pct:.1f}% 偏大')
        elif pnl_pct <= -4.0:
            score += 18
            reasons.append(f'个股回撤 {pnl_pct:.1f}% 需跟踪')

        if item['sector'] == 'Unknown':
            score += 8
            reasons.append('行业信息缺失，分散评估不完整')

        if score >= 60:
            level = 'high'
        elif score >= 25:
            level = 'medium'
        else:
            level = 'low'
            if not reasons:
                reasons.append('当前个股风险信号平稳')

        individual_risks.append(
            {
                'ts_code': ts_code,
                'name': item['name'],
                'risk_level': level,
                'score': score,
                'reasons': reasons,
            }
        )

    concentration_risk = bool(single_breaches)
    max_drawdown_breached = drawdown_pct <= DEFAULT_RULE_CONFIG['portfolio_max_drawdown_pct']

    sector_counter = Counter(sectors)
    topic_breaches: list[dict[str, Any]] = []
    for sector, count in sector_counter.items():
        if count >= 3:
            topic_breaches.append({'sector': sector, 'count': count, 'reason': '行业集中度偏高'})

    high_count = sum(1 for r in individual_risks if r['risk_level'] == 'high')
    medium_count = sum(1 for r in individual_risks if r['risk_level'] == 'medium')

    if max_drawdown_breached or high_count >= 2 or concentration_risk:
        overall = 'high'
    elif medium_count >= 2 or unique_sector_count < DEFAULT_RULE_CONFIG['min_sector_diversity']:
        overall = 'medium'
    else:
        overall = 'low'

    summary = {
        'holding_count': len(evaluated_rows),
        'total_market_value': round(total_market_value, 2),
        'total_cost_value': round(total_cost_value, 2),
        'portfolio_drawdown_pct': round(drawdown_pct, 2),
        'max_drawdown_breached': bool(max_drawdown_breached),
        'concentration_risk': bool(concentration_risk),
        'sector_diversity_score': round(sector_diversity_score, 2),
    }

    return {
        'portfolio_summary': summary,
        'rule_config': dict(DEFAULT_RULE_CONFIG),
        'individual_risks': individual_risks,
        'overall_risk_level': overall,
        'single_position_breaches': single_breaches,
        'topic_breaches': topic_breaches,
        'event_day_blocks': [],
    }


def render_portfolio_risk_lines(summary: dict) -> list[str]:
    """Render portfolio risk summary as markdown-friendly lines."""
    if not isinstance(summary, dict):
        return ['- 风险摘要不可用。']

    lines: list[str] = []
    portfolio = summary.get('portfolio_summary') or {}
    rules = summary.get('rule_config') or DEFAULT_RULE_CONFIG

    lines.append(
        '- 组合概览：持仓 {count} 只；市值 {mv:,.2f}；成本 {cv:,.2f}。'.format(
            count=int(portfolio.get('holding_count') or 0),
            mv=float(portfolio.get('total_market_value') or 0.0),
            cv=float(portfolio.get('total_cost_value') or 0.0),
        )
    )
    lines.append(
        '- 组合回撤：{dd:.2f}%（阈值 {th:.2f}%）{flag}'.format(
            dd=float(portfolio.get('portfolio_drawdown_pct') or 0.0),
            th=float(rules.get('portfolio_max_drawdown_pct') or -8.0),
            flag='，已触发' if portfolio.get('max_drawdown_breached') else '，未触发',
        )
    )
    lines.append(
        '- 集中度：{status}；行业分散得分 {score:.2f}（最低建议 {min_div}）'.format(
            status='偏高' if portfolio.get('concentration_risk') else '可控',
            score=float(portfolio.get('sector_diversity_score') or 0.0),
            min_div=int(rules.get('min_sector_diversity') or 3),
        )
    )

    individual = summary.get('individual_risks') or []
    high_items = [item for item in individual if (item or {}).get('risk_level') == 'high']
    if high_items:
        names = '；'.join(f"{item.get('name') or item.get('ts_code')}({item.get('score', 0)})" for item in high_items[:5])
        lines.append(f'- 个股高风险：{names}')
    else:
        lines.append('- 个股层面暂无高风险项。')

    return lines
