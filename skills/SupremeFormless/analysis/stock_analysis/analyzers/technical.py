"""技术面分析（Part 3）—— 薄封装调用 technical_forecast。"""

from typing import Optional

from ..models import PartResult


def analyze(code: str) -> PartResult:
    """调用 technical_forecast 做技术分析，返回 PartResult。

    使用 forecaster.predict() 获取预测结果，然后格式化为 Markdown。
    """
    try:
        # 延迟 import 避免循环依赖
        from analysis.technical_forecast.forecaster import predict
        result = predict(ts_code=code)
        markdown = _format_technical(code, result)
    except Exception as e:
        markdown = f"> ⚠️ 技术分析暂时不可用：{e}"
    return PartResult(phase="technical", title="## 三、技术分析", markdown=markdown)


def _format_technical(code: str, result: dict) -> str:
    """将予测 dict 渲染为 Markdown 段落。"""
    lines = []

    status = result.get("status", "ok")
    name_label = f"{code}"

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
