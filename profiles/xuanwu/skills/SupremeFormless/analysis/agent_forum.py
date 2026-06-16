"""Lightweight investment forum for evening report fact packs.

The forum is deterministic by design: it only derives claims, risks, and
conditional actions from facts extracted from ``fetch_all_data()`` output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Mapping


T1 = "T1"
T2 = "T2"
T3 = "T3"
T4 = "T4"

ROLE_DATA_VALIDATOR = "数据校验员"
ROLE_BULL = "看多分析员"
ROLE_BEAR = "看空分析员"
ROLE_RISK = "风控员"
ROLE_MODERATOR = "主持人"

HIGH_CONFIDENCE_TIERS = {T1, T2}
SENTIMENT_TIERS = {T3, T4}


@dataclass(frozen=True)
class Fact:
    """A single evidence item extracted from the report fact pack."""

    id: str
    tier: str
    source: str
    summary: str
    value: Any = None
    weight: float = 1.0
    stale: bool = False
    fallback: bool = False
    defaulted: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tier": self.tier,
            "source": self.source,
            "summary": self.summary,
            "weight": round(self.weight, 3),
            "stale": self.stale,
            "fallback": self.fallback,
            "defaulted": self.defaulted,
            "tags": list(self.tags),
        }


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _coerce_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(text[:10] if fmt == "%Y-%m-%d" else text[:8], fmt).date()
        except ValueError:
            continue
    return None


def _fact_weight(tier: str, *, stale: bool = False, fallback: bool = False, defaulted: bool = False) -> float:
    base = {T1: 1.0, T2: 0.82, T3: 0.55, T4: 0.35}.get(tier, 0.45)
    if defaulted:
        base *= 0.58
    if fallback:
        base *= 0.65
    if stale:
        base *= 0.55
    return max(0.1, min(1.0, base))


def _confidence(*facts: Fact, base: float = 0.62) -> float:
    if not facts:
        return 0.0
    avg_weight = sum(f.weight for f in facts) / len(facts)
    strong_bonus = 0.12 if any(f.tier in HIGH_CONFIDENCE_TIERS for f in facts) else 0.0
    weak_penalty = 0.10 if all(f.tier in SENTIMENT_TIERS for f in facts) else 0.0
    value = base * avg_weight + strong_bonus - weak_penalty
    return round(max(0.1, min(0.95, value)), 2)


def _new_fact(
    facts: list[Fact],
    tier: str,
    source: str,
    summary: str,
    *,
    value: Any = None,
    stale: bool = False,
    fallback: bool = False,
    defaulted: bool = False,
    tags: tuple[str, ...] = (),
) -> Fact:
    fact = Fact(
        id=f"fact_{len(facts) + 1:03d}",
        tier=tier,
        source=source,
        summary=summary,
        value=value,
        weight=_fact_weight(tier, stale=stale, fallback=fallback, defaulted=defaulted),
        stale=stale,
        fallback=fallback,
        defaulted=defaulted,
        tags=tags,
    )
    facts.append(fact)
    return fact


def _extract_facts(fact_pack: Mapping[str, Any]) -> list[Fact]:
    facts: list[Fact] = []
    trade_date = _coerce_date(fact_pack.get("trade_date"))
    stale_report = bool(trade_date and (date.today() - trade_date).days > 3)

    data_health = fact_pack.get("data_health") or {}
    if isinstance(data_health, Mapping) and data_health:
        if data_health.get("data_health_risk"):
            missing = data_health.get("missing_indices") or []
            if isinstance(missing, list):
                missing_names = []
                for item in missing:
                    if not item:
                        continue
                    if isinstance(item, Mapping):
                        missing_names.append(str(item.get("name") or item.get("ts_code") or item).strip())
                    else:
                        missing_names.append(str(item).strip())
            else:
                missing_names = [str(missing).strip()]
            checked_table = str(data_health.get("checked_table") or "行情表").strip()
            checked_date = str(data_health.get("trade_date") or "").strip()
            missing_text = "、".join(name for name in missing_names if name) or "关键指数"
            _new_fact(
                facts,
                T1,
                "data_health",
                f"关键指数行情缺失{len(missing_names) or 1}项：{missing_text}；已检查{checked_table} {checked_date}".strip(),
                value=data_health,
                fallback=True,
                tags=("data_quality", "bearish"),
            )
        else:
            _new_fact(
                facts,
                T1,
                "data_health",
                "关键指数数据健康检查未提示阻断性风险",
                value=data_health,
                tags=("health", "bullish"),
            )

    market = fact_pack.get("market_performance") or {}
    if isinstance(market, Mapping):
        direction = str(market.get("market_direction") or "震荡")
        probability = _safe_float(market.get("market_probability"), 55.0)
        breadth = _safe_float(market.get("market_breadth_score"), 0.0)
        _new_fact(
            facts,
            T1,
            "market_performance",
            f"市场方向为{direction}，概率{probability:.0f}%，广度分{breadth:+.2f}",
            value={"direction": direction, "probability": probability, "breadth": breadth},
            stale=stale_report,
            tags=("market", "bullish" if direction == "看涨" else "bearish" if direction == "看跌" else "neutral"),
        )
        indices = market.get("indices") or {}
        if isinstance(indices, Mapping) and indices:
            pcts = [_safe_float(item.get("pct_chg")) for item in indices.values() if isinstance(item, Mapping)]
            if pcts:
                avg_pct = sum(pcts) / len(pcts)
                min_pct = min(pcts)
                _new_fact(
                    facts,
                    T1,
                    "market_performance.indices",
                    f"主要指数平均涨跌幅{avg_pct:+.2f}%，最低涨跌幅{min_pct:+.2f}%",
                    value={"avg_pct": avg_pct, "min_pct": min_pct},
                    stale=stale_report,
                    tags=("market", "bullish" if avg_pct > 0.3 else "bearish" if avg_pct < -0.3 else "neutral"),
                )
        else:
            _new_fact(
                facts,
                T1,
                "market_performance.indices",
                "主要指数明细缺失，无法交叉验证大盘方向",
                fallback=True,
                defaulted=True,
                tags=("data_quality", "bearish"),
            )

    sentiment = fact_pack.get("market_sentiment") or {}
    if isinstance(sentiment, Mapping) and sentiment:
        score = _safe_float(sentiment.get("score"), 50.0)
        defaulted = abs(score - 50.0) < 0.01 and not sentiment.get("total")
        label = str(sentiment.get("label") or "中性")
        _new_fact(
            facts,
            T3,
            "market_sentiment",
            f"市场情绪评分{score:.0f}/100（{label}）",
            value={"score": score, "label": label},
            defaulted=defaulted,
            tags=("sentiment", "bullish" if score >= 60 else "bearish" if score < 45 else "neutral"),
        )

    pool_rows = list(fact_pack.get("pool_rows") or [])
    if pool_rows:
        scores = [_safe_float(row[6]) for row in pool_rows if isinstance(row, (list, tuple)) and len(row) > 6]
        if scores:
            top_score = max(scores)
            avg_score = sum(scores) / len(scores)
            _new_fact(
                facts,
                T1,
                "pool_rows",
                f"推荐池{len(pool_rows)}只，最高分{top_score:.1f}，均分{avg_score:.1f}",
                value={"count": len(pool_rows), "top_score": top_score, "avg_score": avg_score},
                stale=stale_report,
                tags=("pool", "bullish" if top_score >= 70 else "bearish" if avg_score < 50 else "neutral"),
            )
    else:
        _new_fact(
            facts,
            T1,
            "pool_rows",
            "推荐池为空或未取到评分数据",
            fallback=True,
            tags=("pool", "data_quality", "bearish"),
        )

    holdings = list(fact_pack.get("holdings") or [])
    holding_scores = fact_pack.get("holding_scores") or {}
    if holdings:
        weak = 0
        strong = 0
        scored = 0
        for holding in holdings:
            if not isinstance(holding, Mapping):
                continue
            ts_code = str(holding.get("ts_code") or "")
            score = holding_scores.get(ts_code, {}) if isinstance(holding_scores, Mapping) else {}
            total = _safe_float(score.get("total_score"), 0.0) if isinstance(score, Mapping) else 0.0
            if total:
                scored += 1
                weak += int(total < 55)
                strong += int(total >= 70)
        _new_fact(
            facts,
            T1,
            "holdings",
            f"持仓{len(holdings)}只，其中高分持仓{strong}只、偏弱持仓{weak}只、已评分{scored}只",
            value={"count": len(holdings), "strong": strong, "weak": weak, "scored": scored},
            stale=stale_report,
            fallback=scored < len(holdings),
            tags=("holdings", "bullish" if strong > weak else "bearish" if weak > strong else "neutral"),
        )
    else:
        _new_fact(facts, T1, "holdings", "当前未检测到持仓数据", tags=("holdings", "neutral"))

    news = list(fact_pack.get("important_news") or [])
    if news:
        negative_words = ("利空", "下调", "处罚", "亏损", "暴跌", "风险", "监管", "negative", "bearish")
        negative_count = 0
        for item in news:
            if not isinstance(item, Mapping):
                continue
            text = f"{item.get('title') or ''} {item.get('content') or ''} {item.get('sentiment') or ''}".lower()
            negative_count += int(any(word.lower() in text for word in negative_words))
        _new_fact(
            facts,
            T2,
            "important_news",
            f"重磅新闻{len(news)}条，负面/风险关键词{negative_count}条",
            value={"count": len(news), "negative_count": negative_count},
            tags=("news", "bearish" if negative_count else "neutral"),
        )
    else:
        _new_fact(
            facts,
            T2,
            "important_news",
            "重磅新闻为空，消息面对结论支撑不足",
            fallback=True,
            tags=("news", "data_quality"),
        )

    strong_boards = list(fact_pack.get("strong_boards") or [])
    if strong_boards:
        top_names = [
            str(item.get("board_name") or item.get("name") or "").strip()
            for item in strong_boards[:5]
            if isinstance(item, Mapping)
        ]
        _new_fact(
            facts,
            T2,
            "strong_boards",
            f"强势板块数量{len(strong_boards)}，前列板块：{'、'.join(top_names) or '未命名'}",
            value={"count": len(strong_boards), "top_names": top_names},
            tags=("sector", "bullish"),
        )

    return facts


def _facts_by_tag(facts: list[Fact], tag: str) -> list[Fact]:
    return [fact for fact in facts if tag in fact.tags]


def _claim(claim: str, facts: list[Fact], role: str, *, base: float = 0.62) -> dict[str, Any]:
    return {
        "claim": claim,
        "evidence_ids": [fact.id for fact in facts],
        "role": role,
        "confidence": _confidence(*facts, base=base),
    }


def _risk(risk: str, severity: str, fact: Fact, source: str | None = None) -> dict[str, Any]:
    return {
        "risk": risk,
        "severity": severity,
        "source": source or fact.id,
    }


def _data_validator(facts: list[Fact]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    claims: list[dict[str, Any]] = []
    risks: list[dict[str, Any]] = []
    quality_facts = _facts_by_tag(facts, "data_quality")
    if quality_facts:
        claims.append(_claim("输入数据存在缺口或降权项，结论需要以观察和触发条件表达", quality_facts, ROLE_DATA_VALIDATOR, base=0.7))
        for fact in quality_facts:
            severity = "high" if fact.tier == T1 else "medium"
            risks.append(_risk(f"数据质量风险：{fact.summary}", severity, fact))
    else:
        support = [fact for fact in facts if fact.tier == T1][:2]
        if support:
            claims.append(_claim("核心数据可用于生成当日晚报观察草案", support, ROLE_DATA_VALIDATOR, base=0.68))
    for fact in facts:
        if fact.stale:
            risks.append(_risk(f"数据过期风险：{fact.summary}", "high", fact))
        elif fact.fallback or fact.defaulted:
            risks.append(_risk(f"降权数据风险：{fact.summary}", "medium", fact))
    return claims, risks


def _bull_analyst(facts: list[Fact]) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    bullish = [fact for fact in _facts_by_tag(facts, "bullish") if fact.tier in HIGH_CONFIDENCE_TIERS]
    sentiment_support = _facts_by_tag(facts, "sentiment")
    if bullish:
        claims.append(_claim("T1/T2数据中存在看多支撑，可作为关注方向的候选证据", bullish[:3], ROLE_BULL, base=0.66))
    if bullish and sentiment_support:
        claims.append(_claim("情绪信号仅作为辅助验证，不单独升级为强结论", [bullish[0], sentiment_support[0]], ROLE_BULL, base=0.58))
    return claims


def _bear_analyst(facts: list[Fact]) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    bearish = [fact for fact in _facts_by_tag(facts, "bearish") if fact.tier in HIGH_CONFIDENCE_TIERS]
    if bearish:
        claims.append(_claim("T1/T2数据中存在看空或防御支撑，需要降低新增决策权重", bearish[:3], ROLE_BEAR, base=0.66))
    sentiment_bearish = [fact for fact in _facts_by_tag(facts, "bearish") if fact.tier in SENTIMENT_TIERS]
    if sentiment_bearish:
        claims.append(_claim("情绪偏弱只能作为辅助警示，不能单独形成强卖出结论", sentiment_bearish[:2], ROLE_BEAR, base=0.52))
    return claims


def _risk_officer(facts: list[Fact]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    claims: list[dict[str, Any]] = []
    risks: list[dict[str, Any]] = []
    bearish = _facts_by_tag(facts, "bearish")
    for fact in bearish:
        if fact.tier == T1 and fact.weight >= 0.55:
            risks.append(_risk(f"高优先级风险信号：{fact.summary}", "high", fact))
        elif fact.tier in {T1, T2}:
            risks.append(_risk(f"中优先级风险信号：{fact.summary}", "medium", fact))
    unreliable = [fact for fact in facts if fact.weight < 0.5]
    if unreliable:
        claims.append(_claim("低权重信号不得进入无条件结论", unreliable[:4], ROLE_RISK, base=0.7))
    return claims, risks


def _disagreements(facts: list[Fact]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    bullish_market = [f for f in _facts_by_tag(facts, "bullish") if "market" in f.tags or "pool" in f.tags]
    bearish_market = [f for f in _facts_by_tag(facts, "bearish") if "market" in f.tags or "pool" in f.tags or "data_quality" in f.tags]
    if bullish_market and bearish_market:
        output.append(
            {
                "topic": "进攻性仓位是否提升",
                "bull_view": f"看多方依据{bullish_market[0].id}认为可保留关注方向",
                "bear_view": f"看空方依据{bearish_market[0].id}认为需要等待确认",
                "evidence_ids": [bullish_market[0].id, bearish_market[0].id],
            }
        )
    sentiment = _facts_by_tag(facts, "sentiment")
    tier12 = [f for f in facts if f.tier in HIGH_CONFIDENCE_TIERS]
    if sentiment and tier12:
        output.append(
            {
                "topic": "情绪信号权重",
                "bull_view": f"情绪可参考{sentiment[0].id}辅助观察短线热度",
                "bear_view": f"主持规则要求以{tier12[0].id}等T1/T2事实为强结论基础",
                "evidence_ids": [sentiment[0].id, tier12[0].id],
            }
        )
    return output


def _final_actions(facts: list[Fact], claims: list[dict[str, Any]], risks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    bullish_t12 = [fact for fact in _facts_by_tag(facts, "bullish") if fact.tier in HIGH_CONFIDENCE_TIERS and fact.weight >= 0.55]
    bearish_t12 = [fact for fact in _facts_by_tag(facts, "bearish") if fact.tier in HIGH_CONFIDENCE_TIERS]
    quality = _facts_by_tag(facts, "data_quality")

    if quality:
        actions.append(
            {
                "action": "先复核数据缺口，再把结论限定为观察草案",
                "condition": "相关数据源补齐或下一次调度验证通过后再提高结论权重",
                "priority": "high",
                "evidence_ids": [fact.id for fact in quality[:3]],
            }
        )
    if bearish_t12:
        actions.append(
            {
                "action": "降低新增仓位评估优先级，保留防御观察",
                "condition": "风险事实继续出现，或指数/持仓评分跌破既有触发条件",
                "priority": "high" if any(fact.tier == T1 and fact.weight >= 0.55 for fact in bearish_t12) else "medium",
                "evidence_ids": [fact.id for fact in bearish_t12[:3]],
            }
        )
    if bullish_t12:
        priority = "medium" if risks else "high"
        actions.append(
            {
                "action": "把高分方向列入候选观察池",
                "condition": "T1/T2事实保持有效，且风险项未继续扩大时再评估分批执行方案",
                "priority": priority,
                "evidence_ids": [fact.id for fact in bullish_t12[:3]],
            }
        )

    sentiment_only = [fact for fact in facts if fact.tier in SENTIMENT_TIERS]
    if sentiment_only and not bullish_t12 and not bearish_t12:
        actions.append(
            {
                "action": "仅记录情绪观察，不形成强结论",
                "condition": "等待T1/T2级别市场、评分或数据健康事实确认",
                "priority": "low",
                "evidence_ids": [sentiment_only[0].id],
            }
        )

    if not actions and facts:
        actions.append(
            {
                "action": "维持中性观察草案",
                "condition": "下一交易日补充T1/T2事实后重新辩论",
                "priority": "low",
                "evidence_ids": [facts[0].id],
            }
        )

    return actions


def run_agent_forum(fact_pack: Mapping[str, Any]) -> dict[str, Any]:
    """Run the five-role forum and return structured JSON-serializable output."""
    facts = _extract_facts(fact_pack)

    claims: list[dict[str, Any]] = []
    risks: list[dict[str, Any]] = []

    validator_claims, validator_risks = _data_validator(facts)
    claims.extend(validator_claims)
    risks.extend(validator_risks)
    claims.extend(_bull_analyst(facts))
    claims.extend(_bear_analyst(facts))
    risk_claims, risk_items = _risk_officer(facts)
    claims.extend(risk_claims)
    risks.extend(risk_items)

    disagreements = _disagreements(facts)
    actions = _final_actions(facts, claims, risks)

    return {
        "facts": [fact.as_json() for fact in facts],
        "claims": claims,
        "risks": _dedupe_by_text(risks, "risk"),
        "disagreements": disagreements,
        "final_actions": actions,
    }


def _dedupe_by_text(items: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    seen: set[str] = set()
    output: list[dict[str, Any]] = []
    for item in items:
        text = str(item.get(key) or "")
        source = str(item.get("source") or "")
        marker = f"{text}|{source}"
        if marker in seen:
            continue
        seen.add(marker)
        output.append(item)
    return output


def format_agent_forum_report(agent_forum: Mapping[str, Any], *, limit: int = 4) -> str:
    """Format forum JSON into readable report prose for human-facing output."""
    lines: list[str] = ["**轻量投研论坛**："]

    claims = list(agent_forum.get("claims") or [])
    risks = list(agent_forum.get("risks") or [])
    disagreements = list(agent_forum.get("disagreements") or [])
    final_actions = list(agent_forum.get("final_actions") or [])

    if claims:
        lines.extend(["", "**核心观点**"])
        for item in claims[:limit]:
            role = str(item.get("role") or "投研角色")
            claim = str(item.get("claim") or "").strip()
            confidence = _safe_float(item.get("confidence"), 0.0)
            suffix = f"（置信度 {confidence:.0%}）" if confidence else ""
            evidence = _format_evidence_ids(item.get("evidence_ids"))
            lines.append(f"- {role}：{claim}{suffix}{evidence}")

    if risks:
        lines.extend(["", "**主要风险**"])
        for item in risks[:limit]:
            severity = _severity_label(str(item.get("severity") or "medium"))
            risk = str(item.get("risk") or "").strip()
            source = str(item.get("source") or "").strip()
            source_text = f"（依据 {source}）" if source else ""
            lines.append(f"- {severity}{risk}{source_text}")

    if disagreements:
        lines.extend(["", "**分歧焦点**"])
        for item in disagreements[:limit]:
            topic = str(item.get("topic") or "未命名议题").strip()
            bull_view = str(item.get("bull_view") or "").strip()
            bear_view = str(item.get("bear_view") or "").strip()
            lines.append(f"- {topic}：{bull_view}；{bear_view}")

    if final_actions:
        lines.extend(["", "**行动草案**"])
        for item in final_actions[:limit]:
            priority = _priority_label(str(item.get("priority") or "medium"))
            action = str(item.get("action") or "").strip()
            condition = str(item.get("condition") or "").strip()
            condition_text = f"；触发条件：{condition}" if condition else ""
            evidence = _format_evidence_ids(item.get("evidence_ids"))
            lines.append(f"- {priority} {action}{condition_text}{evidence}")

    if len(lines) == 1:
        lines.append("暂无足够事实形成投研论坛结论。")
    return "\n".join(lines)


def _format_evidence_ids(value: Any) -> str:
    if not isinstance(value, (list, tuple)) or not value:
        return ""
    ids = [str(item) for item in value if item]
    return f"（证据：{', '.join(ids)}）" if ids else ""


def _severity_label(value: str) -> str:
    return {
        "high": "高风险：",
        "medium": "中风险：",
        "low": "低风险：",
    }.get(value.lower(), value or "中")


def _priority_label(value: str) -> str:
    return {
        "high": "高优先级",
        "medium": "中优先级",
        "low": "低优先级",
    }.get(value.lower(), value or "中优先级")
