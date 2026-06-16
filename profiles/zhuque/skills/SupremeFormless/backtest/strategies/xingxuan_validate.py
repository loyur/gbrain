# -*- coding: utf-8 -*-
"""星选推荐筛选效果评估策略。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Any, Iterable
import os
import re

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.data.tushare_mcp_client import call_tushare

from ..core.base_strategy import BacktestStrategy
from ..core.data_fetcher import BacktestDataFetcher
from ..core.dependencies import require_pandas


REPORT_DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")
TABLE_SPLIT_RE = re.compile(r"(?<!\\)\|")
DEFAULT_HORIZONS = (10,)
DEFAULT_BENCHMARK = "000300.SH"
DEFAULT_REPORT_DIR = Path(__file__).resolve().parents[3] / "logs" / "xingxuan"


class XingxuanValidateError(RuntimeError):
    """星选评估异常。"""


@dataclass
class XingxuanRecommendation:
    trade_date: str
    symbol: str
    name: str = ""
    rank: int | None = None
    info_score: float | None = None
    technical_score: float | None = None
    composite_score: float | None = None
    reason: str = ""
    report_path: str = ""


@dataclass
class HorizonPerformance:
    horizon: int
    target_date: str | None
    return_pct: float | None
    benchmark_return_pct: float | None
    excess_return_pct: float | None
    max_drawdown_pct: float | None


@dataclass
class RecommendationEvaluation:
    trade_date: str
    symbol: str
    name: str
    rank: int | None
    report_path: str
    entry_price: float | None
    horizons: dict[int, HorizonPerformance] = field(default_factory=dict)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["horizons"] = {key: asdict(value) for key, value in self.horizons.items()}
        return payload


@dataclass
class HorizonAggregate:
    horizon: int
    sample_count: int
    win_rate: float | None
    avg_return_pct: float | None
    avg_excess_return_pct: float | None
    max_drawdown_pct: float | None


@dataclass
class ReportEvaluation:
    trade_date: str
    report_path: str
    recommendations: list[RecommendationEvaluation]
    aggregates: dict[int, HorizonAggregate]

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "report_path": self.report_path,
            "recommendations": [item.to_dict() for item in self.recommendations],
            "aggregates": {key: asdict(value) for key, value in self.aggregates.items()},
        }


@dataclass
class XingxuanEvaluationSummary:
    strategy_name: str
    benchmark_code: str
    reports: list[ReportEvaluation]
    overall: dict[int, HorizonAggregate]
    selected_reports: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_name": self.strategy_name,
            "benchmark_code": self.benchmark_code,
            "reports": [item.to_dict() for item in self.reports],
            "overall": {key: asdict(value) for key, value in self.overall.items()},
            "selected_reports": list(self.selected_reports),
        }


def _require_tushare():
    try:
        import tushare as ts
    except ModuleNotFoundError as exc:
        raise ImportError("星选评估依赖 tushare，请先安装 tushare") from exc
    return ts


def _format_date(value: str) -> str:
    text = str(value).strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) != 8:
        return text
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"


def _compact_date(value: str) -> str:
    return _format_date(value).replace("-", "")


def _safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _mean(values: Iterable[float | None]) -> float | None:
    sample = [float(item) for item in values if item is not None]
    return float(mean(sample)) if sample else None


def _pct(value: float | None) -> str:
    return "N/A" if value is None else f"{value * 100:.2f}%"


def _split_markdown_row(line: str) -> list[str]:
    cells = TABLE_SPLIT_RE.split(line.strip())
    if cells and not cells[0]:
        cells = cells[1:]
    if cells and not cells[-1]:
        cells = cells[:-1]
    return [cell.replace("\\|", "|").strip() for cell in cells]


def _extract_report_date(path: Path, content: str) -> str:
    match = REPORT_DATE_RE.search(content) or REPORT_DATE_RE.search(path.name)
    if not match:
        raise XingxuanValidateError(f"无法识别报告日期: {path}")
    return match.group(1)


class XingxuanValidateStrategy(BacktestStrategy):
    """评估星选推荐在 T+10 持有窗口下的表现。"""

    def __init__(
        self,
        reports_dir: str | Path | None = None,
        benchmark_code: str = DEFAULT_BENCHMARK,
        horizons: Iterable[int] = DEFAULT_HORIZONS,
        tushare_token: str | None = None,
    ) -> None:
        self.reports_dir = Path(reports_dir or DEFAULT_REPORT_DIR)
        self.benchmark_code = benchmark_code
        self.horizons = tuple(sorted({int(item) for item in horizons if int(item) > 0})) or DEFAULT_HORIZONS
        self.tushare_token = (tushare_token or "").strip()
        self._recommendations_by_date: dict[str, list[XingxuanRecommendation]] = {}

    def get_name(self) -> str:
        return "XingxuanValidateStrategy"

    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        recommendations = self._recommendations_by_date.get(trade_date, [])
        if not recommendations:
            return []
        positions = state.get("positions", {})
        cash = float(state.get("cash", 0.0))
        candidates = [item for item in recommendations if item.symbol not in positions]
        if cash <= 0 or not candidates:
            return []
        allocation = cash / len(candidates)
        return [
            {
                "action": "buy",
                "symbol": item.symbol,
                "target_value": allocation,
                "reason": f"星选推荐第 {item.rank or 0} 名",
            }
            for item in candidates
        ]

    def list_report_paths(self, days: int | None = None) -> list[Path]:
        if not self.reports_dir.exists():
            return []
        paths = sorted(
            self.reports_dir.glob("*.md"),
            key=lambda item: (self._report_sort_key(item), item.name),
            reverse=True,
        )
        if days is not None and days > 0:
            paths = paths[:days]
        return paths

    def _report_sort_key(self, path: Path) -> str:
        match = REPORT_DATE_RE.search(path.name)
        return match.group(1) if match else datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")

    def parse_report(self, path: str | Path) -> list[XingxuanRecommendation]:
        report_path = Path(path)
        content = report_path.read_text(encoding="utf-8")
        trade_date = _extract_report_date(report_path, content)
        lines = content.splitlines()
        header_index = next(
            (
                index
                for index, line in enumerate(lines)
                if line.strip().startswith("|") and "股票代码" in line and "股票名称" in line
            ),
            None,
        )

        recommendations: list[XingxuanRecommendation] = []
        if header_index is not None:
            for line in lines[header_index + 2 :]:
                if not line.strip().startswith("|"):
                    break
                cells = _split_markdown_row(line)
                if len(cells) < 7:
                    continue
                symbol = normalize_ts_code(cells[1])
                if not symbol:
                    continue
                recommendations.append(
                    XingxuanRecommendation(
                        trade_date=trade_date,
                        symbol=symbol,
                        name=cells[2],
                        rank=int(cells[0]) if cells[0].isdigit() else None,
                        info_score=_safe_float(cells[3]),
                        technical_score=_safe_float(cells[4]),
                        composite_score=_safe_float(cells[5]),
                        reason=cells[6],
                        report_path=str(report_path),
                    )
                )

        if recommendations:
            return recommendations

        fallback_seen: set[str] = set()
        for line in lines:
            for raw_code in re.findall(r"\b(?:SH|SZ)?\d{6}(?:\.(?:SH|SZ))?\b", line.upper()):
                symbol = normalize_ts_code(raw_code)
                if not symbol or symbol in fallback_seen:
                    continue
                fallback_seen.add(symbol)
                recommendations.append(
                    XingxuanRecommendation(
                        trade_date=trade_date,
                        symbol=symbol,
                        name=symbol,
                        report_path=str(report_path),
                    )
                )
        return recommendations

    def load_recommendations(self, report_paths: Iterable[str | Path]) -> list[XingxuanRecommendation]:
        recommendations: list[XingxuanRecommendation] = []
        grouped: dict[str, list[XingxuanRecommendation]] = {}
        for path in report_paths:
            parsed = self.parse_report(path)
            recommendations.extend(parsed)
            if parsed:
                grouped.setdefault(parsed[0].trade_date, []).extend(parsed)
        self._recommendations_by_date = grouped
        return recommendations

    def build_data_fetcher(self, recommendations: Iterable[XingxuanRecommendation]) -> BacktestDataFetcher:
        items = list(recommendations)
        if not items:
            raise XingxuanValidateError("未解析到任何星选推荐，无法构建行情数据")

        symbols = sorted({item.symbol for item in items if item.symbol})
        trade_dates = sorted({item.trade_date for item in items})
        start_date = (datetime.strptime(trade_dates[0], "%Y-%m-%d") - timedelta(days=20)).strftime("%Y-%m-%d")
        end_date = (datetime.strptime(trade_dates[-1], "%Y-%m-%d") + timedelta(days=45)).strftime("%Y-%m-%d")

        token = self.tushare_token or os.environ.get("TUSHARE_TOKEN", "").strip()
        ts = None
        pro = None
        if token:
            try:
                ts = _require_tushare()
                ts.set_token(token)
                pro = ts.pro_api(token)
            except Exception:
                ts = None
                pro = None

        price_data: dict[str, dict[str, dict[str, float]]] = {}
        for symbol in [*symbols, self.benchmark_code]:
            rows = self._fetch_price_rows(ts=ts, pro=pro, symbol=symbol, start_date=start_date, end_date=end_date)
            if rows:
                price_data[symbol] = rows

        trading_dates = sorted({date for date_map in price_data.values() for date in date_map})
        if not trading_dates:
            raise XingxuanValidateError("Tushare 未返回可用行情，无法评估星选报告")

        return BacktestDataFetcher(
            price_data=price_data if price_data else {"__PLACEHOLDER__": {}},
            trading_dates=trading_dates,
            metadata={
                "benchmark_code": self.benchmark_code,
                "recommendation_count": len(items),
                "report_count": len({item.report_path for item in items}),
            },
        )

    def _fetch_price_rows(
        self,
        *,
        ts: Any | None,
        pro: Any | None,
        symbol: str,
        start_date: str,
        end_date: str,
    ) -> dict[str, dict[str, float]]:
        pd = require_pandas("星选评估")
        start_compact = _compact_date(start_date)
        end_compact = _compact_date(end_date)

        if symbol == self.benchmark_code:
            rows = call_tushare("index_daily", ts_code=symbol, start_date=start_compact, end_date=end_compact)
            frame = pd.DataFrame(rows)
        else:
            rows = call_tushare("daily", ts_code=symbol, start_date=start_compact, end_date=end_compact)
            frame = pd.DataFrame(rows)
            if frame.empty and ts is not None and pro is not None:
                # SDK fallback: MCP/HTTP daily 不可用时保留原 pro_bar 复权行情路径。
                frame = ts.pro_bar(
                    api=pro,
                    ts_code=symbol,
                    asset="E",
                    adj="hfq",
                    start_date=start_compact,
                    end_date=end_compact,
                )

        if frame is None or frame.empty:
            return {}

        frame = frame.sort_values("trade_date").reset_index(drop=True)
        for column in ("open", "high", "low", "close"):
            if column in frame.columns:
                frame[column] = pd.to_numeric(frame[column], errors="coerce")

        rows: dict[str, dict[str, float]] = {}
        for _, row in frame.iterrows():
            trade_date = _format_date(str(row["trade_date"]))
            close = _safe_float(row.get("close"))
            if close is None:
                continue
            rows[trade_date] = {
                "open": _safe_float(row.get("open")) or close,
                "high": _safe_float(row.get("high")) or close,
                "low": _safe_float(row.get("low")) or close,
                "close": close,
            }
        return rows

    def evaluate(self, report_paths: Iterable[str | Path] | None = None, days: int | None = None) -> XingxuanEvaluationSummary:
        selected_paths = [Path(path) for path in (report_paths or self.list_report_paths(days=days))]
        recommendations = self.load_recommendations(selected_paths)
        if not recommendations:
            return XingxuanEvaluationSummary(
                strategy_name=self.get_name(),
                benchmark_code=self.benchmark_code,
                reports=[],
                overall={},
                selected_reports=[str(path) for path in selected_paths],
            )

        data_fetcher = self.build_data_fetcher(recommendations)
        market_dates = data_fetcher.get_trading_dates()
        if not market_dates:
            raise XingxuanValidateError("未获取到交易日历")

        reports: list[ReportEvaluation] = []
        grouped = self._recommendations_by_date
        for trade_date in sorted(grouped):
            items = [self._evaluate_recommendation(item, data_fetcher, market_dates) for item in grouped[trade_date]]
            reports.append(
                ReportEvaluation(
                    trade_date=trade_date,
                    report_path=items[0].report_path if items else "",
                    recommendations=items,
                    aggregates=self._aggregate(items),
                )
            )

        overall = self._aggregate(
            recommendation
            for report in reports
            for recommendation in report.recommendations
        )
        return XingxuanEvaluationSummary(
            strategy_name=self.get_name(),
            benchmark_code=self.benchmark_code,
            reports=reports,
            overall=overall,
            selected_reports=[str(path) for path in selected_paths],
        )

    def _evaluate_recommendation(
        self,
        recommendation: XingxuanRecommendation,
        data_fetcher: BacktestDataFetcher,
        market_dates: list[str],
    ) -> RecommendationEvaluation:
        entry_price = data_fetcher.get_price(recommendation.symbol, recommendation.trade_date)
        if entry_price is None:
            entry_price = data_fetcher.get_latest_price(recommendation.symbol, recommendation.trade_date)

        benchmark_entry = data_fetcher.get_price(self.benchmark_code, recommendation.trade_date)
        if benchmark_entry is None:
            benchmark_entry = data_fetcher.get_latest_price(self.benchmark_code, recommendation.trade_date)

        horizons: dict[int, HorizonPerformance] = {}
        for horizon in self.horizons:
            target_date = self._resolve_target_date(market_dates, recommendation.trade_date, horizon)
            target_price = data_fetcher.get_latest_price(recommendation.symbol, target_date) if target_date else None
            benchmark_target = data_fetcher.get_latest_price(self.benchmark_code, target_date) if target_date else None
            return_pct = self._calc_return(entry_price, target_price)
            benchmark_return_pct = self._calc_return(benchmark_entry, benchmark_target)
            max_drawdown_pct = self._calc_max_drawdown(
                data_fetcher=data_fetcher,
                symbol=recommendation.symbol,
                start_date=recommendation.trade_date,
                end_date=target_date,
                entry_price=entry_price,
            )
            horizons[horizon] = HorizonPerformance(
                horizon=horizon,
                target_date=target_date,
                return_pct=return_pct,
                benchmark_return_pct=benchmark_return_pct,
                excess_return_pct=(return_pct - benchmark_return_pct)
                if return_pct is not None and benchmark_return_pct is not None
                else None,
                max_drawdown_pct=max_drawdown_pct,
            )

        return RecommendationEvaluation(
            trade_date=recommendation.trade_date,
            symbol=recommendation.symbol,
            name=recommendation.name or recommendation.symbol,
            rank=recommendation.rank,
            report_path=recommendation.report_path,
            entry_price=entry_price,
            horizons=horizons,
            reason=recommendation.reason,
        )

    def _resolve_target_date(self, market_dates: list[str], trade_date: str, horizon: int) -> str | None:
        try:
            index = market_dates.index(trade_date)
        except ValueError:
            for idx, current in enumerate(market_dates):
                if current >= trade_date:
                    index = idx
                    break
            else:
                return None
        target_index = index + horizon
        if target_index >= len(market_dates):
            return None
        return market_dates[target_index]

    def _calc_return(self, entry_price: float | None, target_price: float | None) -> float | None:
        if entry_price is None or target_price is None or entry_price <= 0:
            return None
        return float(target_price / entry_price - 1.0)

    def _calc_max_drawdown(
        self,
        *,
        data_fetcher: BacktestDataFetcher,
        symbol: str,
        start_date: str,
        end_date: str | None,
        entry_price: float | None,
    ) -> float | None:
        if not end_date or entry_price is None or entry_price <= 0:
            return None
        trading_dates = data_fetcher.get_trading_dates(start_date=start_date, end_date=end_date)
        if not trading_dates:
            return None
        lows = []
        for trade_date in trading_dates:
            price = data_fetcher.get_latest_price(symbol, trade_date)
            if price is not None:
                lows.append(price)
        if not lows:
            return None
        return min(float(price / entry_price - 1.0) for price in lows)

    def _aggregate(self, recommendations: Iterable[RecommendationEvaluation]) -> dict[int, HorizonAggregate]:
        items = list(recommendations)
        aggregates: dict[int, HorizonAggregate] = {}
        for horizon in self.horizons:
            returns = [item.horizons[horizon].return_pct for item in items if horizon in item.horizons]
            valid_returns = [item for item in returns if item is not None]
            excess_returns = [
                item.horizons[horizon].excess_return_pct
                for item in items
                if horizon in item.horizons and item.horizons[horizon].excess_return_pct is not None
            ]
            drawdowns = [
                item.horizons[horizon].max_drawdown_pct
                for item in items
                if horizon in item.horizons and item.horizons[horizon].max_drawdown_pct is not None
            ]
            win_rate = (
                sum(1 for value in valid_returns if value > 0) / len(valid_returns)
                if valid_returns
                else None
            )
            avg_return = _mean(valid_returns)
            avg_excess = _mean(excess_returns)
            max_drawdown = min(drawdowns) if drawdowns else None
            aggregates[horizon] = HorizonAggregate(
                horizon=horizon,
                sample_count=len(valid_returns),
                win_rate=win_rate,
                avg_return_pct=avg_return,
                avg_excess_return_pct=avg_excess,
                max_drawdown_pct=max_drawdown,
            )
        return aggregates

    def render_markdown(self, summary: XingxuanEvaluationSummary) -> str:
        horizon = self.horizons[0]
        lines = [
            "# 星选筛选效果评估报告",
            "",
            f"- 策略: {summary.strategy_name}",
            f"- 对比基准: 沪深300 ({summary.benchmark_code})",
            f"- 评估周期: T+{horizon}",
            f"- 评估报告数: {len(summary.reports)}",
            f"- 推荐样本数: {sum(len(report.recommendations) for report in summary.reports)}",
            "",
            "## 汇总指标",
            "",
            "| 指标 | 数值 |",
            "| --- | ---: |",
        ]

        overall = summary.overall.get(horizon) if summary.overall else None
        if overall is not None:
            lines.extend(
                [
                    f"| 胜率 | {_pct(overall.win_rate)} |",
                    f"| 平均收益率 | {_pct(overall.avg_return_pct)} |",
                    f"| 平均超额收益 | {_pct(overall.avg_excess_return_pct)} |",
                    f"| 最大回撤 | {_pct(overall.max_drawdown_pct)} |",
                ]
            )
        else:
            lines.extend(
                [
                    "| 胜率 | N/A |",
                    "| 平均收益率 | N/A |",
                    "| 平均超额收益 | N/A |",
                    "| 最大回撤 | N/A |",
                ]
            )

        if not summary.reports:
            lines.extend(["", "> 未找到可评估的星选报告。"])
            return "\n".join(lines).strip() + "\n"

        for report in summary.reports:
            lines.extend(
                [
                    "",
                    f"## {report.trade_date}",
                    "",
                    f"- 报告路径: `{report.report_path}`",
                    f"- 推荐股票数: {len(report.recommendations)}",
                    "",
                    "### 当日报告汇总",
                    "",
                    "| 指标 | 数值 |",
                    "| --- | ---: |",
                ]
            )
            aggregate = report.aggregates.get(horizon)
            if aggregate is not None:
                lines.extend(
                    [
                        f"| 胜率 | {_pct(aggregate.win_rate)} |",
                        f"| 平均收益率 | {_pct(aggregate.avg_return_pct)} |",
                        f"| 平均超额收益 | {_pct(aggregate.avg_excess_return_pct)} |",
                        f"| 最大回撤 | {_pct(aggregate.max_drawdown_pct)} |",
                    ]
                )
            else:
                lines.extend(
                    [
                        "| 胜率 | N/A |",
                        "| 平均收益率 | N/A |",
                        "| 平均超额收益 | N/A |",
                        "| 最大回撤 | N/A |",
                    ]
                )

            lines.extend(
                [
                    "",
                    "### 个股明细",
                    "",
                    "| 排名 | 股票代码 | 股票名称 | T+10收益率 | T+10超额收益 | 推荐理由 |",
                    "| --- | --- | --- | ---: | ---: | --- |",
                ]
            )
            for item in report.recommendations:
                t10 = item.horizons.get(horizon)
                lines.append(
                    "| {rank} | {symbol} | {name} | {t10_ret} | {t10_excess} | {reason} |".format(
                        rank=item.rank or "-",
                        symbol=item.symbol.replace("|", "\\|"),
                        name=(item.name or item.symbol).replace("|", "\\|"),
                        t10_ret=_pct(t10.return_pct if t10 else None),
                        t10_excess=_pct(t10.excess_return_pct if t10 else None),
                        reason=(item.reason or "-").replace("|", "\\|"),
                    )
                )

        return "\n".join(lines).strip() + "\n"
