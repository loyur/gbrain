"""
买入策略模块 — 决定买什么、买多少

纯计算模块，不直接操作 DB 或 QMT。
输入数据由调用方从 DB 获取后传入。

市场环境判断（新增）：
  - 先判断市场环境（大盘情绪 + 指数走势 + 涨跌停对比）
  - 市场偏弱（恐慌/下跌趋势）→ 直接休息，不交易
  - 市场中性或强势 → 才执行买入

买入信号来源（统一入池后再做双门槛过滤）：
  1. 实盘股票池中的 pending/waiting 股票
  2. 评分达标股（趋势分 > 80 且盈亏分 > 80）
  3. 概念主题热门股
  4. 白起学习报告可落地方向（可选）

排除条件：
  - bias_pct > 5%（追高限制）
  - 已持仓该股
  - 账户最大回撤触发 -8% 红线
  - 市场情绪为"恐慌"
"""
from __future__ import annotations

import logging
import math
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from skills.SupremeFormless.qmt.strategies.load_config import load_qmt_strategy_config

logger = logging.getLogger(__name__)

# ============ 买入排除阈值 ============

_BUY_STRATEGY_CONFIG = load_qmt_strategy_config().get("buy", {})
BIAS_PCT_MAX = float(_BUY_STRATEGY_CONFIG.get("bias_pct_max", 5.0))
TREND_SCORE_MIN = float(_BUY_STRATEGY_CONFIG.get("trend_score_min", 80.0))
PNL_SCORE_MIN = float(_BUY_STRATEGY_CONFIG.get("pnl_score_min", 80.0))
VERIFIED_SCORE_MIN = float(_BUY_STRATEGY_CONFIG.get("verified_score_min", 6.0))
VOL_RATIO_MIN = float(_BUY_STRATEGY_CONFIG.get("vol_ratio_min", 1.2))

# ============ 市场环境判断阈值 ============

SENTIMENT_SCORE_WEAK = 35     # 情绪分 < 35 视为恐慌
SENTIMENT_SCORE_STRONG = 60   # 情绪分 > 60 视为强势
INDEX_DROP_3D_MAX = -3.0      # 3 日跌幅超过 3% 视为下跌趋势
LIMIT_DOWN_RATIO = 0.15       # 跌停家数占比 > 15% 视为极端弱势

# ============ 白起学习报告路径 ============

LEARNING_REPORTS_DIR = Path(
    os.environ.get(
        "LEARNING_REPORTS_DIR",
        "/Users/loyuruan/.hermes/workspace/memory/knowledge/auto_investing_learning",
    )
)



def _summarize_returns_by_signal(rows: list[dict[str, Any]], periods: tuple[int, ...]) -> dict[str, Any]:
    """按买入信号样本统计 N 日收益分布。"""
    summary: dict[str, Any] = {}
    for period in periods:
        key = f"ret_{period}d"
        values = []
        for row in rows:
            try:
                value = float(row.get(key))
            except (TypeError, ValueError):
                continue
            if math.isnan(value):
                continue
            values.append(value)
        if not values:
            summary[key] = {"count": 0, "win_rate": None, "avg_return": None, "median_return": None}
            continue
        ordered = sorted(values)
        mid = len(ordered) // 2
        median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
        summary[key] = {
            "count": len(values),
            "win_rate": sum(1 for item in values if item > 0) / len(values),
            "avg_return": sum(values) / len(values),
            "median_return": median,
            "min_return": min(values),
            "max_return": max(values),
        }
    return summary


def _buy_feedback_suggestions(result: dict[str, Any]) -> list[str]:
    """根据买入信号命中率给出阈值和仓位反馈建议。"""
    suggestions: list[str] = []
    ret20 = (result.get("return_distribution") or {}).get("ret_20d") or {}
    win_rate = ret20.get("win_rate")
    avg_return = ret20.get("avg_return")
    if not result.get("sample_count"):
        return ["买入信号样本为空，建议先补齐推荐池入池日期与 stock_daily 行情后再评估阈值"]
    if win_rate is None:
        return ["买入后 20 日收益样本不足，暂不建议调整评分阈值或仓位比例"]
    if win_rate >= 0.58 and (avg_return or 0) > 0:
        suggestions.append("买入信号 20 日命中率较好，当前评分阈值 80 与仓位 40% 可继续观察")
    elif win_rate < 0.45 or (avg_return is not None and avg_return < 0):
        suggestions.append("买入信号有效性偏弱，建议回望比较评分阈值 85/90，并下调单信号仓位比例")
    else:
        suggestions.append("买入信号有效性中性，建议保持阈值 80，小步评估 30%-40% 仓位区间")
    return suggestions


def validate_buy_signals(
    start_date: str | None = None,
    end_date: str | None = None,
    periods: tuple[int, ...] = (10, 20),
) -> dict[str, Any]:
    """用回望模块验证买入信号命中率与信号后 N 日收益分布。

    只读查询推荐池、评分和行情数据，不修改评分阈值或仓位比例。
    """
    try:
        import psycopg
        from psycopg.rows import dict_row
        from skills.SupremeFormless.backtest.core.data_fetcher import fetch_pool_and_prices
        from skills.SupremeFormless.core.settings import get_db_url
    except ModuleNotFoundError as exc:
        return {"module": "qmt_buy", "status": "error", "error": f"缺少依赖: {exc}"}

    if end_date is None:
        end_date = datetime.now().strftime("%Y-%m-%d")
    if start_date is None:
        start_date = "2020-01-01"

    period_tuple = tuple(int(item) for item in periods if int(item) > 0) or (20,)
    with psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=5) as conn:
        df = fetch_pool_and_prices(conn, start_date=start_date, end_date=end_date, periods=period_tuple)

    if df.empty:
        result = {
            "module": "qmt_buy",
            "status": "ok",
            "sample_count": 0,
            "current_params": {"score_threshold": 80, "position_ratio": 0.40},
            "return_distribution": {},
        }
        result["suggestions"] = _buy_feedback_suggestions(result)
        return result

    rows = df.to_dict("records")
    return_distribution = _summarize_returns_by_signal(rows, period_tuple)
    ret20 = return_distribution.get("ret_20d") or return_distribution.get(f"ret_{period_tuple[-1]}d") or {}
    result = {
        "module": "qmt_buy",
        "status": "ok",
        "sample_count": int(len(df)),
        "current_params": {"score_threshold": 80, "position_ratio": 0.40},
        "hit_rate": ret20.get("win_rate"),
        "return_distribution": return_distribution,
        "periods": list(period_tuple),
    }
    result["suggestions"] = _buy_feedback_suggestions(result)
    return result


class BuyStrategy:
    """买入策略 — 决定买什么、买多少"""

    def __init__(
        self,
        bias_pct_max: float = BIAS_PCT_MAX,
        trend_score_min: float = TREND_SCORE_MIN,
        pnl_score_min: float = PNL_SCORE_MIN,
        verified_score_min: float = VERIFIED_SCORE_MIN,
    ):
        self.bias_pct_max = bias_pct_max
        self.trend_score_min = trend_score_min
        self.pnl_score_min = pnl_score_min
        self.verified_score_min = verified_score_min

    @staticmethod
    def _safe_float(value: Any, default: float = 0.0) -> float:
        try:
            return float(value if value is not None else default)
        except (TypeError, ValueError):
            return default

    def _passes_volume_confirmation(self, stock: Dict[str, Any]) -> bool:
        raw_ratio = stock.get("vol_ratio")
        if raw_ratio is None:
            logger.debug("量能核验缺失 vol_ratio: %s", stock.get("ts_code"))
            return False
        vol_ratio = self._safe_float(raw_ratio, 0.0)
        return vol_ratio >= VOL_RATIO_MIN

    def _get_pnl_score(self, stock: Dict[str, Any]) -> float:
        return self._safe_float(stock.get("pnl_score"), 0.0)

    def _passes_score_gate(self, stock: Dict[str, Any]) -> bool:
        """买入候选需同时满足趋势分和盈亏分双门槛。"""
        trend_score = self._safe_float(stock.get("trend_score"), 0.0)
        pnl_score = self._get_pnl_score(stock)
        return trend_score > self.trend_score_min and pnl_score > self.pnl_score_min

    def _passes_verified_score_gate(self, stock: Dict[str, Any]) -> bool:
        """回望 verified_score 门禁；无回望数据时放行（避免新候选被全部拦截）。"""
        ts_code = str(stock.get("ts_code") or "").strip().upper()
        if not ts_code:
            return False
        from skills.SupremeFormless.qmt.strategies.score_gate import get_gate_status

        status = get_gate_status(ts_code)
        reason = status.get("reason", "")
        verified_score = status.get("verified_score")

        # 无回望数据时放行，不拦截新候选
        if reason == "missing_verified_score" or reason == "gate_query_failed":
            logger.info(
                "回望门禁放行 %s: 无回望数据(reason=%s)，默认通过",
                ts_code, reason,
            )
            return True

        if isinstance(verified_score, (int, float)) and float(verified_score) < self.verified_score_min:
            logger.info(
                "排除回望门禁未通过 %s: verified_score %.2f 低于门槛 %.2f",
                ts_code,
                verified_score,
                self.verified_score_min,
            )
            return False
        if status.get("allow"):
            return True
        logger.info(
            "排除回望门禁未通过 %s: reason=%s verified_score=%s threshold=%s",
            ts_code,
            reason,
            status.get("verified_score"),
            status.get("threshold"),
        )
        return False

    def _combined_score(self, stock: Dict[str, Any]) -> float:
        trend_score = self._safe_float(stock.get("trend_score"), 0.0)
        pnl_score = self._get_pnl_score(stock)
        return trend_score + pnl_score

    def _passes_trend_confirmation(self, stock: Dict[str, Any]) -> bool:
        close = self._safe_float(
            stock.get("current_price", stock.get("close", stock.get("intent_price"))),
            0.0,
        )
        ma20 = self._safe_float(stock.get("ma20"), 0.0)
        ma60 = self._safe_float(stock.get("ma60"), 0.0)
        macd_hist = self._safe_float(stock.get("macd_hist"), float("-inf"))
        prev_macd_hist = self._safe_float(stock.get("prev_macd_hist"), float("-inf"))
        return close > ma20 > ma60 and macd_hist > prev_macd_hist and macd_hist > 0

    # ============ 市场环境判断 ============

    def assess_market_environment(
        self,
        market_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        判断市场环境，决定是否允许买入。

        数据来源：
          1. market_sentiment_daily 表的 sentiment_score / sentiment_label
          2. 上证/沪深300 近期走势（market_data 中传入）
          3. 涨停/跌停家数对比

        Args:
            market_data:
                - sentiment: str, 情绪标签（恐慌/偏空/中性/偏多/贪婪）
                - sentiment_score: float, 情绪评分（0-100）
                - index_3d_change: float, 主要指数 3 日涨跌幅（%）
                - limit_up_count: int, 涨停家数（可选）
                - limit_down_count: int, 跌停家数（可选）
                - total_stock_count: int, 总股票数（可选）

        Returns:
            {
                "environment": "strong" | "neutral" | "weak",
                "allow_buy": True/False,
                "reasons": [...],
            }
        """
        reasons: List[str] = []
        allow_buy = True
        env_score = 0  # -2 ~ +2

        sentiment = str(
            market_data.get("sentiment_label")
            or market_data.get("sentiment")
            or "中性"
        ).strip()
        sentiment_score = float(market_data.get("sentiment_score", 50) or 50)

        # 1. 情绪标签判断
        if sentiment in ("恐慌", "极度恐慌"):
            allow_buy = False
            env_score -= 2
            reasons.append(f"市场情绪为「{sentiment}」，暂停买入")
        elif sentiment in ("偏空", "弱势"):
            env_score -= 1
            reasons.append(f"市场情绪为「{sentiment}」，降低仓位")
        elif sentiment in ("偏多", "强势"):
            env_score += 1
            reasons.append(f"市场情绪为「{sentiment}」，可正常买入")
        elif sentiment == "贪婪":
            env_score += 1
            reasons.append(f"市场情绪为「{sentiment}」，注意追高风险")

        # 2. 情绪评分量化判断
        if sentiment_score < SENTIMENT_SCORE_WEAK:
            allow_buy = False
            env_score -= 1
            reasons.append(f"情绪评分 {sentiment_score:.1f} 低于恐慌线 {SENTIMENT_SCORE_WEAK}")
        elif sentiment_score > SENTIMENT_SCORE_STRONG:
            env_score += 1

        trend_desc = str(market_data.get("trend_desc") or market_data.get("direction") or "").strip()
        trend_score = self._safe_float(market_data.get("trend_score"), None)
        if trend_desc:
            if "偏空" in trend_desc or "弱势" in trend_desc or "下行" in trend_desc:
                env_score -= 1
                reasons.append(f"方向描述为「{trend_desc}」，谨慎加权")
            elif "偏多" in trend_desc or "强势" in trend_desc or "上行" in trend_desc:
                env_score += 1
                reasons.append(f"方向描述为「{trend_desc}」，方向偏多")
        if trend_score is not None:
            # Normalize: market_direction_daily uses -1~1 range, scale to 0~100
            normalized_trend_score = trend_score * 100 if abs(trend_score) <= 2.0 else trend_score
            if normalized_trend_score < 40:
                allow_buy = False
                env_score -= 1
                reasons.append(f"方向分 {normalized_trend_score:.1f} 低于 40")
            elif normalized_trend_score >= 65:
                env_score += 1
                reasons.append(f"方向分 {normalized_trend_score:.1f} 走强")

        # 3. 指数近期走势
        index_3d = float(market_data.get("index_3d_change", 0) or 0)
        if index_3d < INDEX_DROP_3D_MAX:
            env_score -= 1
            reasons.append(f"主要指数 3 日跌幅 {index_3d:.1f}%，趋势偏弱")
        elif index_3d > -INDEX_DROP_3D_MAX:
            env_score += 0.5

        # 4. 涨跌停家数对比
        limit_up = int(market_data.get("limit_up_count", 0) or 0)
        limit_down = int(market_data.get("limit_down_count", 0) or 0)
        total_stocks = int(market_data.get("total_stock_count", 5000) or 5000)
        if limit_down > 0 and total_stocks > 0:
            down_ratio = limit_down / total_stocks
            if down_ratio > LIMIT_DOWN_RATIO:
                allow_buy = False
                env_score -= 1
                reasons.append(f"跌停占比 {down_ratio*100:.1f}%（{limit_down}只），极端弱势")

        # 5. debate — removed (争鸣模块已废弃)，此处不再读取争鸣信号。
        # 综合判断
        if env_score <= -2:
            environment = "weak"
            allow_buy = False
        elif env_score <= 0:
            environment = "neutral"
        else:
            environment = "strong"

        result = {
            "environment": environment,
            "allow_buy": allow_buy,
            "reasons": reasons,
            "env_score": env_score,
        }
        logger.info(
            "市场环境判断: %s (score=%.1f, allow_buy=%s)",
            environment, env_score, allow_buy,
        )
        return result

    # ============ 白起学习报告 ============

    @staticmethod
    def get_learning_insights(target_date: Optional[date] = None) -> List[Dict[str, Any]]:
        """
        从白起投资学习报告中提取可落地的投资方向。

        读取 memory/knowledge/auto_investing_learning/ 下最新的学习报告，
        解析其中的「可落地方向」和「主题关键词」，作为买入候选参考。

        Returns:
            list of {
                "theme": str,          # 主题名称
                "direction": str,      # 投资方向描述
                "keywords": list[str], # 关键词（可用于股票匹配）
                "report_date": str,    # 报告日期
            }
        """
        if not LEARNING_REPORTS_DIR.exists():
            logger.debug("学习报告目录不存在: %s", LEARNING_REPORTS_DIR)
            return []

        # 找到最新报告
        reports = sorted(LEARNING_REPORTS_DIR.glob("*.md"), reverse=True)
        if not reports:
            return []

        # 如果指定了日期，尝试找匹配的报告
        if target_date:
            target_name = target_date.strftime("%Y-%m-%d.md")
            matching = [r for r in reports if r.name == target_name]
            if matching:
                reports = matching
            # 否则用最新的

        target_report = reports[0]
        report_date_str = target_report.stem  # e.g., "2026-04-07"

        try:
            content = target_report.read_text(encoding="utf-8")
        except Exception as e:
            logger.warning("读取学习报告失败 %s: %s", target_report, e)
            return []

        insights: List[Dict[str, Any]] = []

        # 按 ## 主题 分割
        sections = content.split("## ")
        for section in sections:
            lines = section.strip().split("\n")
            if not lines:
                continue

            # 提取主题名称（第一个 ### 或第一行）
            theme = ""
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("### "):
                    theme = stripped.lstrip("# ").strip()
                    break
                elif stripped.startswith("主题") and "：" in stripped:
                    theme = stripped.split("：", 1)[1].strip()
                    break
            if not theme:
                continue

            # 提取可落地方向
            direction = ""
            in_direction = False
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("### 可落地方向") or stripped.startswith("## 可落地方向"):
                    in_direction = True
                    continue
                if in_direction:
                    if stripped.startswith("### ") or stripped.startswith("## "):
                        break
                    if stripped.startswith("- "):
                        direction += stripped.lstrip("- ").strip() + "；"

            # 提取关键词
            keywords = []
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("### 核心概念") or stripped.startswith("## 核心概念"):
                    continue
                if stripped.startswith("- **") and "**" in stripped[4:]:
                    # 格式: - **关键词**：描述
                    kw = stripped[4:].split("**")[0].strip()
                    if kw:
                        keywords.append(kw)

            if direction:
                insights.append({
                    "theme": theme,
                    "direction": direction.rstrip("；"),
                    "keywords": keywords[:5],
                    "report_date": report_date_str,
                })

        logger.info(
            "从学习报告 %s 提取 %d 个投资方向",
            report_date_str, len(insights),
        )
        return insights

    # ============ 买入信号生成 ============

    def generate_buy_signals(
        self,
        market_data: Dict[str, Any],
        pool_stocks: List[Dict[str, Any]],
        current_positions: List[Dict[str, Any]],
        available_cash: float,
        include_learning_insights: bool = True,
        market_environment: Dict[str, Any] | None = None,
    ) -> List[Dict[str, Any]]:
        """
        生成买入信号列表。

        Args:
            market_data: 大盘情绪、板块热度等（从 DB 获取）
                - sentiment: str, 市场情绪
                - sentiment_score: float, 情绪评分
                - index_3d_change: float, 3 日涨跌幅
                - limit_up_count / limit_down_count: 涨跌停家数
                - account_state: dict, 账户状态（max_drawdown_pct 等）
            pool_stocks: 实盘股票池中的候选股
                - ts_code, name, status, signal_source
                - bias_pct, trend_score, pnl_score, vol_ratio
                - close/current_price, ma20, ma60, macd_hist, prev_macd_hist
                - intent_price, intent_shares, current_price
            current_positions: 当前持仓列表（ts_code, name）
            available_cash: 可用资金（元）
            include_learning_insights: 是否纳入学习报告方向

        Returns:
            list of buy signal dicts:
                ts_code, name, action="buy", shares, price, reason, priority
        """
        signals: List[Dict[str, Any]] = []
        held_codes = {pos.get("ts_code") for pos in current_positions}

        # ---- 第一步：市场环境判断 ----
        env = market_environment or self.assess_market_environment(market_data)
        if not env["allow_buy"]:
            logger.info("市场环境偏弱，暂停买入: %s", "; ".join(env["reasons"]))
            return []

        # ---- 前置检查：账户最大回撤红线 ----
        account_state = market_data.get("account_state", {})
        max_drawdown = float(account_state.get("max_drawdown_pct", 0))
        if max_drawdown <= -8.0:
            logger.warning("账户最大回撤 %.1f%% 已触发 -8%% 红线，暂停新增买入", max_drawdown)
            return []

        # ---- 候选股收集（统一入池后，再做双门槛过滤） ----
        candidates: List[Dict[str, Any]] = []
        candidate_codes = set()

        def append_candidate(stock: Dict[str, Any], source: str) -> None:
            ts_code = stock.get("ts_code")
            if not ts_code or ts_code in candidate_codes:
                return
            candidate_codes.add(ts_code)
            candidates.append({
                **stock,
                "_source": source,
            })

        # 来源1: 实盘股票池中的 pending/waiting 股票
        for stock in pool_stocks:
            status = str(stock.get("status", ""))
            if status not in ("pending", "waiting"):
                continue
            append_candidate(stock, "pool_pending")

        # 来源2: 双评分达标股
        for stock in pool_stocks:
            if self._passes_score_gate(stock):
                append_candidate(stock, "score_gate")

        # 来源3: 概念主题热门股（从 market_data 传入）
        for stock in market_data.get("hot_topic_stocks", []):
            append_candidate(stock, "hot_topic")

        # 来源4: 学习报告可落地方向（从 market_data 传入匹配的个股）
        if include_learning_insights:
            for stock in market_data.get("learning_matched_stocks", []):
                append_candidate(stock, "learning_insight")

        # ---- 排除过滤 ----
        filtered: List[Dict[str, Any]] = []
        for stock in candidates:
            ts_code = stock.get("ts_code", "")

            # 已持仓排除
            if ts_code in held_codes:
                logger.debug("排除已持仓: %s", ts_code)
                continue

            # 追高排除
            bias_pct = float(stock.get("bias_pct", 0) or 0)
            if bias_pct > self.bias_pct_max:
                logger.debug("排除追高 %s: bias_pct=%.1f%%", ts_code, bias_pct)
                continue

            trend_score = self._safe_float(stock.get("trend_score"), 0.0)
            pnl_score = self._get_pnl_score(stock)
            if trend_score <= self.trend_score_min:
                logger.debug(
                    "排除趋势分不足 %s: trend_score=%.1f, 需 > %.1f",
                    ts_code,
                    trend_score,
                    self.trend_score_min,
                )
                continue

            if pnl_score <= self.pnl_score_min:
                logger.debug(
                    "排除盈亏分不足 %s: pnl_score=%.1f, 需 > %.1f",
                    ts_code,
                    pnl_score,
                    self.pnl_score_min,
                )
                continue

            if not self._passes_volume_confirmation(stock):
                logger.debug("排除量能不足 %s: vol_ratio=%.2f", ts_code, self._safe_float(stock.get("vol_ratio"), 0.0))
                continue

            # 临时回测：跳过趋势二次确认
            #             if not self._passes_trend_confirmation(stock):
            #                 logger.debug("排除趋势二次确认未通过: %s", ts_code)
            #                 continue

            # 无有效价格排除
            price = float(
                stock.get("current_price", 0)
                or stock.get("intent_price", 0)
                or 0
            )
            if price <= 0:
                logger.debug("排除无价格: %s", ts_code)
                continue

            if not self._passes_verified_score_gate(stock):
                continue

            filtered.append({
                **stock,
                "_combined_score": self._combined_score(stock),
            })

        # 只保留双门槛通过的候选，并按 趋势分 + 盈亏分 从高到低排序
        filtered.sort(key=lambda stock: stock.get("_combined_score", 0.0), reverse=True)

        # ---- 生成信号 ----
        for priority, stock in enumerate(filtered, start=1):
            ts_code = stock["ts_code"]
            name = stock.get("name", ts_code)
            price = float(
                stock.get("current_price", 0)
                or stock.get("intent_price", 0)
                or 0
            )
            shares = int(stock.get("intent_shares", 0) or 0)
            source = stock.get("_source", "unknown")
            trend_score = self._safe_float(stock.get("trend_score"), 0.0)
            pnl_score = self._get_pnl_score(stock)
            combined_score = self._combined_score(stock)

            reason_map = {
                "pool_pending": f"实盘池待买，双评分达标 (趋势={trend_score:.0f}, 盈亏={pnl_score:.0f})",
                "score_gate": f"双评分达标 (趋势={trend_score:.0f}, 盈亏={pnl_score:.0f})",
                "hot_topic": f"概念主题热门，双评分达标 (趋势={trend_score:.0f}, 盈亏={pnl_score:.0f})",
                "learning_insight": f"学习报告方向，双评分达标 (趋势={trend_score:.0f}, 盈亏={pnl_score:.0f})",
            }

            signals.append({
                "ts_code": ts_code,
                "name": name,
                "action": "buy",
                "shares": shares,  # 0 表示待资金管理模块计算
                "price": price,
                "reason": reason_map.get(source, source),
                "priority": priority,
                "source": source,
                "bias_pct": float(stock.get("bias_pct", 0) or 0),
                "bias20": float(stock.get("bias20", stock.get("bias_pct", 0)) or 0),
                "ma20": float(stock.get("ma20", 0) or 0),
                "ma60": float(stock.get("ma60", 0) or 0),
                "total_score": float(stock.get("total_score", 0) or 0),
                "tech_score": float(stock.get("tech_score", 0) or 0),
                "trend_score": trend_score,
                "pnl_score": pnl_score,
                "combined_score": combined_score,
            })

        # 按双评分综合分排序后生成的 priority 兜底再排一次
        signals.sort(key=lambda s: s.get("priority", 99))
        logger.info("生成买入信号 %d 只（过滤前 %d 只）", len(signals), len(candidates))
        return signals
