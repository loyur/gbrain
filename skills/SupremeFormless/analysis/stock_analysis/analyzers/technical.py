# -*- coding: utf-8 -*-
"""技术面分析（Part 3）。

两段式输出：
  3.1 技术指标分析（talib 计算 MA/MACD/RSI/KDJ/BOLL/量能/关键位）
  3.2 历史相似走势预判（委托 technical_forecast，1d/5d/10d 涨跌概率）

任一段失败不阻断另一段。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import numpy as np
import pandas as pd

from ..models import PartResult

logger = logging.getLogger(__name__)


def analyze(code: str) -> PartResult:
    """执行技术指标分析 + 历史相似走势预判，返回 PartResult。

    两段独立计算，任一失败降级为该段的 ⚠️ 提示，不阻断另一段。
    """
    # ── 3.1 技术指标分析 ──
    try:
        indicator_md = _compute_technical_indicators(code)
    except Exception as e:
        logger.warning(f"技术指标计算失败 {code}: {e}")
        indicator_md = f"> ⚠️ 技术指标分析暂时不可用：{e}"

    # ── 3.2 历史相似走势预判 ──
    try:
        from analysis.technical_forecast.forecaster import predict
        result = predict(ts_code=code)
        forecast_md = _format_forecast(code, result)
    except Exception as e:
        logger.warning(f"相似走势预判失败 {code}: {e}")
        forecast_md = f"> ⚠️ 历史相似走势预判暂时不可用：{e}"

    # ── 拼接 ──
    parts: list[str] = ["### 3.1 技术指标分析", "", indicator_md, "",
                        "### 3.2 历史相似走势预判（1d/5d/10d）", "", forecast_md]
    markdown = "\n".join(parts)

    return PartResult(phase="technical", title="## 三、技术分析", markdown=markdown)


# ════════════════════════════════════════════════════════════════════════
# 3.1 技术指标分析（talib）
# ════════════════════════════════════════════════════════════════════════


def _compute_technical_indicators(code: str) -> str:
    """用 talib 计算技术指标并渲染为 Markdown。

    需要 ~6 个月日线数据（60 日均线 + BOLL 需要足够窗口）。
    """
    import talib

    from analysis.technical_forecast.fetcher import fetch_history_by_lookback

    df = fetch_history_by_lookback(code, "1y")
    if df is None or df.empty or len(df) < 30:
        return f"> ⚠️ 数据不足（{len(df) if df is not None else 0} 行），无法计算技术指标（需 ≥30 日）"

    # 确保字段类型正确
    close = df["close"].astype(float).values
    high = df["high"].astype(float).values
    low = df["low"].astype(float).values
    volume = df["volume"].astype(float).values

    last_close = float(close[-1])
    last_date = str(df["trade_date"].iloc[-1])[:10]
    last_pct = float(df["pct_chg"].iloc[-1]) if "pct_chg" in df.columns else 0.0

    lines: list[str] = [f"**最新收盘：** {last_date}  ¥{last_close:.2f}  ({last_pct:+.2f}%)", ""]

    # ── 均线系统 ──
    try:
        ma5 = float(talib.MA(close, timeperiod=5)[-1])
        ma10 = float(talib.MA(close, timeperiod=10)[-1])
        ma20 = float(talib.MA(close, timeperiod=20)[-1])
        ma60 = float(talib.MA(close, timeperiod=60)[-1]) if len(close) >= 60 else None

        # 判断多空头排列
        short_mas = [ma5, ma10, ma20]
        is_bull_arrange = all(short_mas[i] >= short_mas[i + 1] for i in range(len(short_mas) - 1))
        is_bear_arrange = all(short_mas[i] <= short_mas[i + 1] for i in range(len(short_mas) - 1))

        if is_bull_arrange:
            arrange_desc = "多头排列（短期均线依次抬升，趋势向上）"
        elif is_bear_arrange:
            arrange_desc = "空头排列（短期均线依次下压，趋势向下）"
        else:
            arrange_desc = "交织纠缠（无明显趋势）"

        ma_parts = [f"MA5={ma5:.2f}", f"MA10={ma10:.2f}", f"MA20={ma20:.2f}"]
        if ma60 is not None and not np.isnan(ma60):
            ma_parts.append(f"MA60={ma60:.2f}")
            # 价格与 MA60 关系（牛熊分界）
            if last_close > ma60:
                ma_parts.append("价格站上 MA60（中期偏强）")
            else:
                ma_parts.append("价格跌破 MA60（中期偏弱）")

        # 价格与 MA20 关系
        if last_close > ma20:
            price_ma_desc = "价格在 MA20 之上"
        else:
            price_ma_desc = "价格在 MA20 之下"

        lines.append(f"**均线系统：** {' | '.join(ma_parts)}")
        lines.append(f"- 排列：{arrange_desc}，{price_ma_desc}")
        lines.append("")
    except Exception as e:
        logger.debug(f"MA 计算失败: {e}")

    # ── MACD ──
    try:
        macd, signal, hist = talib.MACD(close, fastperiod=12, slowperiod=26, signalperiod=9)
        last_macd = float(macd[-1])
        last_signal = float(signal[-1])
        last_hist = float(hist[-1])
        prev_hist = float(hist[-2]) if len(hist) >= 2 else 0.0

        if np.isnan(last_macd) or np.isnan(last_signal):
            pass
        else:
            # 金叉/死叉判断（看 hist 由负转正 / 由正转负）
            if last_hist > 0 and prev_hist <= 0:
                macd_desc = "金叉形成（柱状由负转正，看多信号）"
            elif last_hist < 0 and prev_hist >= 0:
                macd_desc = "死叉形成（柱状由正转负，看空信号）"
            elif last_hist > 0:
                if last_hist > prev_hist:
                    macd_desc = "红柱放大（多头动能增强）"
                else:
                    macd_desc = "红柱缩小（多头动能减弱）"
            else:
                if last_hist < prev_hist:
                    macd_desc = "绿柱放大（空头动能增强）"
                else:
                    macd_desc = "绿柱缩小（空头动能减弱）"

            # DIF 与 DEA 关系
            if last_macd > last_signal:
                dif_desc = "DIF 在 DEA 之上"
            else:
                dif_desc = "DIF 在 DEA 之下"

            lines.append(f"**MACD(12,26,9)：** DIF={last_macd:.3f} | DEA={last_signal:.3f} | 柱状={last_hist:.3f}")
            lines.append(f"- {dif_desc}，{macd_desc}")
            lines.append("")
    except Exception as e:
        logger.debug(f"MACD 计算失败: {e}")

    # ── RSI ──
    try:
        rsi = talib.RSI(close, timeperiod=14)
        last_rsi = float(rsi[-1])
        if not np.isnan(last_rsi):
            if last_rsi >= 80:
                rsi_desc = "严重超买（回调风险高）"
            elif last_rsi >= 70:
                rsi_desc = "进入超买区（短期承压）"
            elif last_rsi <= 20:
                rsi_desc = "严重超卖（反弹机会）"
            elif last_rsi <= 30:
                rsi_desc = "进入超卖区（短期超跌）"
            elif last_rsi >= 50:
                rsi_desc = "中性偏强"
            else:
                rsi_desc = "中性偏弱"
            lines.append(f"**RSI(14)：** {last_rsi:.1f}，{rsi_desc}")
            lines.append("")
    except Exception as e:
        logger.debug(f"RSI 计算失败: {e}")

    # ── KDJ（STOCH） ──
    try:
        slowk, slowd = talib.STOCH(high, low, close, fastk_period=9, slowk_period=3,
                                    slowk_matype=1, slowd_period=3, slowd_matype=1)
        last_k = float(slowk[-1])
        last_d = float(slowd[-1])
        # J = 3K - 2D
        last_j = 3 * last_k - 2 * last_d
        if not (np.isnan(last_k) or np.isnan(last_d)):
            if last_j >= 100:
                kdj_desc = "J 值超买严重（≥100，短期见顶风险）"
            elif last_j >= 80:
                kdj_desc = "J 值进入超买区"
            elif last_j <= 0:
                kdj_desc = "J 值超卖严重（≤0，短期见底机会）"
            elif last_j <= 20:
                kdj_desc = "J 值进入超卖区"
            else:
                # 金叉/死叉
                prev_k = float(slowk[-2])
                prev_d = float(slowd[-2])
                if last_k > last_d and prev_k <= prev_d:
                    kdj_desc = "金叉（K 上穿 D，看多）"
                elif last_k < last_d and prev_k >= prev_d:
                    kdj_desc = "死叉（K 下穿 D，看空）"
                elif last_k > last_d:
                    kdj_desc = "K 在 D 之上（偏多）"
                else:
                    kdj_desc = "K 在 D 之下（偏空）"
            lines.append(f"**KDJ(9,3,3)：** K={last_k:.1f} | D={last_d:.1f} | J={last_j:.1f}，{kdj_desc}")
            lines.append("")
    except Exception as e:
        logger.debug(f"KDJ 计算失败: {e}")

    # ── 布林带 ──
    try:
        upper, middle, lower = talib.BBANDS(close, timeperiod=20, nbdevup=2, nbdevdn=2)
        last_upper = float(upper[-1])
        last_middle = float(middle[-1])
        last_lower = float(lower[-1])
        if not any(np.isnan([last_upper, last_middle, last_lower])):
            # 位置判断
            if last_close >= last_upper:
                boll_desc = "触及/突破上轨（压力位，超买）"
            elif last_close <= last_lower:
                boll_desc = "触及/跌破下轨（支撑位，超卖）"
            else:
                # 位置百分比
                pos_pct = (last_close - last_lower) / (last_upper - last_lower) * 100 if last_upper > last_lower else 50
                boll_desc = f"位于带内 {pos_pct:.0f}% 位置"

            # 带宽（收口/开口）
            prev_width = float(upper[-6]) - float(lower[-6]) if len(upper) >= 6 else 0
            curr_width = last_upper - last_lower
            if curr_width < prev_width * 0.8:
                width_desc = "带宽收口（变盘临近）"
            elif curr_width > prev_width * 1.2:
                width_desc = "带宽开口（趋势加速）"
            else:
                width_desc = "带宽稳定"

            lines.append(f"**布林带(20,2)：** 上轨={last_upper:.2f} | 中轨={last_middle:.2f} | 下轨={last_lower:.2f}")
            lines.append(f"- 价格{boll_desc}；{width_desc}")
            lines.append("")
    except Exception as e:
        logger.debug(f"BOLL 计算失败: {e}")

    # ── 量能分析 ──
    try:
        if len(volume) >= 21:
            avg_vol_20 = float(np.mean(volume[-21:-1]))  # 过去 20 日均量（不含当日）
            last_vol = float(volume[-1])
            vol_ratio = last_vol / avg_vol_20 if avg_vol_20 > 0 else 1.0

            if vol_ratio >= 2.0:
                vol_desc = "显著放量"
            elif vol_ratio >= 1.5:
                vol_desc = "放量"
            elif vol_ratio >= 1.0:
                vol_desc = "温和放量"
            elif vol_ratio >= 0.5:
                vol_desc = "缩量"
            else:
                vol_desc = "显著缩量"

            # 量价配合
            if last_pct > 0 and vol_ratio >= 1.0:
                pv_desc = "放量上涨（量价配合良好）"
            elif last_pct > 0 and vol_ratio < 0.7:
                pv_desc = "缩量上涨（上攻乏力）"
            elif last_pct < 0 and vol_ratio >= 1.0:
                pv_desc = "放量下跌（抛压较大）"
            elif last_pct < 0 and vol_ratio < 0.7:
                pv_desc = "缩量下跌（杀跌动能不足）"
            else:
                pv_desc = "量价基本均衡"

            lines.append(f"**量能：** 量比={vol_ratio:.2f}，{vol_desc}，{pv_desc}")
            lines.append("")
    except Exception as e:
        logger.debug(f"量能计算失败: {e}")

    # ── 关键位（支撑/压力） ──
    try:
        # 支撑/压力候选：近 60 日高低点 + 布林带 + MA20
        lookback_n = min(60, len(close))
        recent_high = float(np.max(high[-lookback_n:]))
        recent_low = float(np.min(low[-lookback_n:]))

        support_candidates = []
        pressure_candidates = []

        # MA20
        try:
            ma20_val = float(talib.MA(close, timeperiod=20)[-1])
            if not np.isnan(ma20_val):
                if last_close > ma20_val:
                    support_candidates.append(("MA20", ma20_val))
                else:
                    pressure_candidates.append(("MA20", ma20_val))
        except Exception:
            pass

        # 布林带
        try:
            upper, middle, lower = talib.BBANDS(close, timeperiod=20, nbdevup=2, nbdevdn=2)
            last_upper = float(upper[-1])
            last_lower = float(lower[-1])
            last_middle = float(middle[-1])
            if not np.isnan(last_upper):
                pressure_candidates.append(("布林上轨", last_upper))
            if not np.isnan(last_lower):
                support_candidates.append(("布林下轨", last_lower))
            if not np.isnan(last_middle):
                if last_close > last_middle:
                    support_candidates.append(("布林中轨", last_middle))
                else:
                    pressure_candidates.append(("布林中轨", last_middle))
        except Exception:
            pass

        # 近期低点 / 高点
        if last_close > recent_low:
            support_candidates.append((f"{lookback_n}日低点", recent_low))
        if last_close < recent_high:
            pressure_candidates.append((f"{lookback_n}日高点", recent_high))

        # 取距离当前价格最近的支撑/压力
        support_candidates.sort(key=lambda x: abs(last_close - x[1]))
        pressure_candidates.sort(key=lambda x: abs(last_close - x[1]))

        if support_candidates:
            s_name, s_val = support_candidates[0]
            lines.append(f"**近期支撑：** ¥{s_val:.2f}（{s_name}）")
        if pressure_candidates:
            p_name, p_val = pressure_candidates[0]
            lines.append(f"**近期压力：** ¥{p_val:.2f}（{p_name}）")
        lines.append("")
    except Exception as e:
        logger.debug(f"关键位计算失败: {e}")

    return "\n".join(lines)


# ════════════════════════════════════════════════════════════════════════
# 3.2 历史相似走势预判（technical_forecast）
# ════════════════════════════════════════════════════════════════════════


def _format_forecast(code: str, result: dict) -> str:
    """将 technical_forecast 预测结果渲染为 Markdown 段落。"""
    lines: list[str] = []

    status = result.get("status", "ok")

    if status == "no_data":
        lines.append(f"**{result.get('message', '数据不足')}**")
        lines.append("")
        return "\n".join(lines)

    if status == "low_similarity":
        lines.append(f"> ⚠️ **{result.get('message', '')}**")
        lines.append("")

    # 基础信息
    ws = result.get("window_start", "?")
    we = result.get("window_end", "?")
    lookback = result.get("lookback_period", "3y")
    lines.append(f"近期窗口：20 交易日（{ws} ~ {we}）")
    lines.append(f"历史检索：过去 {lookback}，K=10")
    lines.append("")

    # 概率分布表
    lines.append("| 周期 | 上涨↑ | 横盘→ | 下跌↓ | 期望收益 | 95% 置信区间 | 案例数 |")
    lines.append("|------|--------|--------|--------|----------|--------------|--------|")
    for h in [1, 5, 10]:
        hd = result.get("horizons", {}).get(h, {})
        if not hd:
            continue
        label = f"{h}d"
        up = hd.get("up_prob", 0)
        flat = hd.get("flat_prob", 0)
        down = hd.get("down_prob", 0)
        er = hd.get("expected_return", 0)
        cl = hd.get("conf_low", 0)
        ch = hd.get("conf_high", 0)
        cc = hd.get("case_count", 0)
        ret_str = f"{er:+.2f}%"
        conf_str = f"[{cl:+.2f}%, {ch:+.2f}%]"
        lines.append(f"| {label} | {up:.1f}% | {flat:.1f}% | {down:.1f}% | {ret_str} | {conf_str} | {cc} |")

    lines.append("")
    avg_sim = result.get("avg_similarity", 0)
    lines.append(f"*案例相似度均值：{avg_sim:.3f}*")
    lines.append("")

    # Top 5 相似案例（10日周期）
    lines.append("**Top 5 相似历史案例（10日后续走势）**")
    lines.append("| # | 匹配起始 | 相似度 | 后续 10 日走势 | 累计收益 |")
    lines.append("|---|----------|--------|----------------|----------|")
    h10 = result.get("horizons", {}).get(10, {})
    if h10 and h10.get("cases"):
        for i, case in enumerate(h10["cases"][:5]):
            direction = case.get("direction", "?")
            ret = case.get("followup_return", 0)
            sim = case.get("similarity", 0)
            lines.append(f"| {i+1} | {case['start_date']} | {sim:.3f} | {direction} | {ret:+.2f}% |")
    lines.append("")

    return "\n".join(lines)
