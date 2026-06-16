"""Sector scoring: technical 45%, money flow 35%, theme heat 20%."""

from __future__ import annotations

from statistics import mean

from .models import SectorDataset, SectorRecommendation, SectorScore


def _to_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clip(value: float, lower: float = 0.0, upper: float = 100.0) -> float:
    return max(lower, min(upper, value))


def _tail(values: list[float], window: int) -> list[float]:
    return values[-window:] if len(values) >= window else values[:]


def _ma(values: list[float], window: int) -> float | None:
    items = _tail(values, window)
    if not items:
        return None
    return mean(items)


def _ema(values: list[float], period: int) -> float | None:
    if not values:
        return None
    alpha = 2 / (period + 1)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1 - alpha) * result
    return result


def _rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < 2:
        return None
    deltas = [closes[idx] - closes[idx - 1] for idx in range(1, len(closes))]
    recent = _tail(deltas, period)
    gains = [max(delta, 0.0) for delta in recent]
    losses = [abs(min(delta, 0.0)) for delta in recent]
    avg_gain = mean(gains) if gains else 0.0
    avg_loss = mean(losses) if losses else 0.0
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def _consecutive(values: list[float], positive: bool) -> int:
    count = 0
    for value in reversed(values):
        if (value > 0) == positive and value != 0:
            count += 1
            continue
        break
    return count


class SectorAnalyzer:
    """Analyze sector datasets into advisory recommendations."""

    def score(self, dataset: SectorDataset) -> SectorScore:
        daily = sorted(dataset.daily, key=lambda item: item.trade_date)
        closes = [value for value in (_to_float(item.close) for item in daily) if value is not None and value > 0]
        pct_changes = [(_to_float(item.pct_change) or 0.0) for item in daily]
        net_amounts = [(_to_float(item.net_amount) or 0.0) for item in daily]
        net_rates = [(_to_float(item.net_amount_rate) or 0.0) for item in daily]

        technical_score, technical_metrics = self._technical_score(closes, pct_changes, daily)
        moneyflow_score, money_metrics = self._moneyflow_score(net_amounts, net_rates, daily)
        topic_score, topic_metrics = self._topic_score(dataset.topic)

        total_score = technical_score * 0.45 + moneyflow_score * 0.35 + topic_score * 0.20
        inflow_days = _consecutive(net_amounts, positive=True)
        outflow_days = _consecutive(net_amounts, positive=False)
        latest_net = net_amounts[-1] if net_amounts else 0.0
        latest_rate = net_rates[-1] if net_rates else 0.0
        latest_close = closes[-1] if closes else None
        ma20 = technical_metrics.get("ma20")
        ma60 = technical_metrics.get("ma60")
        technical_breakdown = bool(
            latest_close is not None
            and ((ma20 is not None and latest_close < ma20) or (ma60 is not None and latest_close < ma60))
            and (pct_changes[-1] if pct_changes else 0.0) < 0
        )
        moneyflow_normal = latest_net >= 0 or latest_rate >= -2.0

        flags: list[str] = []
        if inflow_days >= 3:
            flags.append("资金连续流入")
        if outflow_days >= 3:
            flags.append("资金连续流出")
        if technical_breakdown:
            flags.append("技术破位")
        if topic_score >= 70:
            flags.append("题材热度较高")

        metrics = {**technical_metrics, **money_metrics, **topic_metrics}
        return SectorScore(
            identity=dataset.identity,
            trade_date=dataset.trade_date,
            technical_score=_clip(technical_score),
            moneyflow_score=_clip(moneyflow_score),
            topic_score=_clip(topic_score),
            total_score=_clip(total_score),
            moneyflow_normal=moneyflow_normal,
            technical_breakdown=technical_breakdown,
            consecutive_inflow_days=inflow_days,
            consecutive_outflow_days=outflow_days,
            flags=flags,
            metrics=metrics,
        )

    def recommend(self, datasets: list[SectorDataset], trade_date: str | None = None) -> SectorRecommendation:
        scores = [self.score(dataset) for dataset in datasets if dataset.daily]
        if not scores:
            return SectorRecommendation(trade_date=trade_date or "", top=[], avoid=[])

        target_date = trade_date or max(score.trade_date for score in scores)
        top_candidates = [
            score
            for score in scores
            if score.total_score >= 70 and score.moneyflow_normal
        ]
        avoid_candidates = [
            score
            for score in scores
            if score.total_score <= 40
            or (score.consecutive_outflow_days >= 3 and score.technical_breakdown)
        ]
        top = sorted(top_candidates, key=lambda item: item.total_score, reverse=True)[:3]
        avoid = sorted(avoid_candidates, key=lambda item: item.total_score)[:3]
        return SectorRecommendation(trade_date=target_date, top=top, avoid=avoid)

    def _technical_score(
        self,
        closes: list[float],
        pct_changes: list[float],
        daily: list[object],
    ) -> tuple[float, dict[str, float | None]]:
        if not closes:
            return 40.0, {"ma5": None, "ma10": None, "ma20": None, "ma60": None, "rsi": None, "macd": None}

        latest = closes[-1]
        ma5 = _ma(closes, 5)
        ma10 = _ma(closes, 10)
        ma20 = _ma(closes, 20)
        ma60 = _ma(closes, 60)
        rsi = _rsi(closes)
        ema12 = _ema(closes, 12)
        ema26 = _ema(closes, 26)
        macd = (ema12 - ema26) if ema12 is not None and ema26 is not None else None

        score = 40.0
        for ma_value, weight in ((ma5, 8), (ma10, 8), (ma20, 10), (ma60, 8)):
            if ma_value is not None and latest >= ma_value:
                score += weight
        if ma5 is not None and ma10 is not None and ma20 is not None and ma5 >= ma10 >= ma20:
            score += 12
        if macd is not None and macd > 0:
            score += 10
        if rsi is not None and 45 <= rsi <= 75:
            score += 8
        elif rsi is not None and rsi > 85:
            score -= 8
        volume_proxy = self._volume_proxy(daily)
        if volume_proxy > 0:
            score += 6
        if len(closes) >= 20 and latest >= closes[-20]:
            score += 10
        if pct_changes and pct_changes[-1] < -3:
            score -= 8

        return _clip(score), {
            "ma5": ma5,
            "ma10": ma10,
            "ma20": ma20,
            "ma60": ma60,
            "rsi": rsi,
            "macd": macd,
            "volume_proxy_change": volume_proxy,
        }

    def _moneyflow_score(
        self,
        net_amounts: list[float],
        net_rates: list[float],
        daily: list[object],
    ) -> tuple[float, dict[str, float | int]]:
        if not net_amounts:
            return 35.0, {"latest_net_amount": 0.0, "latest_net_amount_rate": 0.0, "main_force_ratio": 0.0}

        latest_net = net_amounts[-1]
        latest_rate = net_rates[-1] if net_rates else 0.0
        inflow_days = _consecutive(net_amounts, positive=True)
        outflow_days = _consecutive(net_amounts, positive=False)
        main_force_ratio = self._main_force_ratio(daily[-1])

        score = 45.0
        score += 18 if latest_net > 0 else -18
        score += _clip(latest_rate * 2, -15, 15)
        if inflow_days >= 5:
            score += 22
        elif inflow_days >= 3:
            score += 14
        if outflow_days >= 5:
            score -= 24
        elif outflow_days >= 3:
            score -= 16
        score += _clip(main_force_ratio * 35, -12, 18)

        return _clip(score), {
            "latest_net_amount": latest_net,
            "latest_net_amount_rate": latest_rate,
            "main_force_ratio": main_force_ratio,
            "inflow_days": inflow_days,
            "outflow_days": outflow_days,
        }

    def _topic_score(self, topic: dict[str, float]) -> tuple[float, dict[str, float]]:
        hot = _to_float(topic.get("hot")) or 0.0
        strength = _to_float(topic.get("strength")) or 0.0
        zt_num = _to_float(topic.get("z_t_num")) or 0.0
        news_heat = _to_float(topic.get("news_heat")) or 0.0

        hot_score = _clip(hot)
        strength_score = _clip(strength)
        limit_up_score = _clip(zt_num * 12)
        news_score = _clip(news_heat * 18)
        score = hot_score * 0.35 + strength_score * 0.35 + limit_up_score * 0.15 + news_score * 0.15
        return _clip(score), {
            "topic_hot": hot,
            "topic_strength": strength,
            "limit_up_count": zt_num,
            "news_heat": news_heat,
        }

    @staticmethod
    def _main_force_ratio(snapshot: object) -> float:
        elg = _to_float(getattr(snapshot, "buy_elg_amount", None)) or 0.0
        large = _to_float(getattr(snapshot, "buy_lg_amount", None)) or 0.0
        medium = abs(_to_float(getattr(snapshot, "buy_md_amount", None)) or 0.0)
        small = abs(_to_float(getattr(snapshot, "buy_sm_amount", None)) or 0.0)
        denom = abs(elg) + abs(large) + medium + small
        if denom <= 0:
            return 0.0
        return (elg + large) / denom

    @staticmethod
    def _volume_proxy(daily: list[object]) -> float:
        if len(daily) < 6:
            return 0.0

        def amount(snapshot: object) -> float:
            values = [
                _to_float(getattr(snapshot, "buy_elg_amount", None)) or 0.0,
                _to_float(getattr(snapshot, "buy_lg_amount", None)) or 0.0,
                _to_float(getattr(snapshot, "buy_md_amount", None)) or 0.0,
                _to_float(getattr(snapshot, "buy_sm_amount", None)) or 0.0,
            ]
            return sum(abs(value) for value in values)

        latest = amount(daily[-1])
        previous = [amount(item) for item in daily[-6:-1]]
        baseline = mean(previous) if previous else 0.0
        if baseline <= 0:
            return 0.0
        return (latest - baseline) / baseline
