#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""
CLI — Technical Forecast 命令行入口

用法：
    python analysis/technical_forecast/cli.py 002600.SZ
    python analysis/technical_forecast/cli.py 002600.SZ --lookback 5y --window 20 --top-k 10
    python analysis/technical_forecast/cli.py 002600.SZ --output json
    python analysis/technical_forecast/cli.py 002600.SZ --horizon 5d
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
import sys as _sys
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in _sys.path:
        _sys.path.insert(0, str(_p))

from skills.SupremeFormless.analysis.technical_forecast import predict

logger = logging.getLogger(__name__)


# ── 免责声明 ──────────────────────────────────────────
DISCLAIMER = """⚠️ 技术预判：历史相似度启发式估计
- 本模块基于"过去 3 年中与近期走势最相似的历史案例"统计后续走势，本质是模式匹配，不是真实概率
- 不预测：政策变化（降准降息、行业监管）、黑天鹅事件（地缘、自然灾害）、资金面冲击（大股东减持、爆仓）、突发停牌/退市
- A 股特有风险：T+1 无法于日内止错、停牌期间无法交易、涨跌停板限制使计算结果在高波动日失真
- 复权限制：前复权可能导致早期价格失真（负值或极接近 0），但日收益率（涨跌幅）不受影响
- 概率是历史经验值，不构成投资建议。历史业绩不代表未来表现"""


def build_stock_name(ts_code: str, result: dict) -> str:
    """尝试获取股票名称，失败时只返回代码。"""
    try:
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
        raw = call_tushare("stock_basic", ts_code=ts_code)
        if raw and raw[0].get("name"):
            return f"{ts_code} {raw[0]['name']}"
    except Exception:
        pass
    return ts_code


def render_markdown(ts_code: str, result: dict) -> str:
    """渲染 Markdown 格式输出。"""
    name = build_stock_name(ts_code, result)

    lines = []
    lines.append(f"## 技术预判 — {name}")
    lines.append("")

    # 基础信息
    ws = result.get("window_start", "?")
    we = result.get("window_end", "?")
    lookback = result.get("lookback_period", "3y")
    lines.append(f"近期窗口：20 交易日 ({ws} ~ {we})")
    lines.append(f"历史检索：过去 {lookback}，K=10")
    lines.append(f"相似度度量：{result.get('similarity_method', 'pearson_volume_hamming')} 复合")
    lines.append(f"温度参数：{result.get('temperature', 0.10)}")
    lines.append("")

    status = result.get("status", "ok")
    if status == "no_data":
        lines.append(f"**{result.get('message', '数据不足')}**")
        lines.append("")
        lines.append(DISCLAIMER)
        return "\n".join(lines)

    if status == "low_similarity":
        lines.append(f"> ⚠️ **{result.get('message', '')}**")
        lines.append("")

    # 概率分布表
    lines.append("### 概率分布")
    lines.append(f"| 周期 | 上涨↑ | 横盘→ | 下跌↓ | 期望收益 | 95% 置信区间 | 案例数 |")
    lines.append(f"|------|--------|--------|--------|----------|--------------|--------|")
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

    # Top 5 相似案例
    lines.append("### Top 5 相似历史案例")
    lines.append(f"| # | 匹配起始 | 相似度 | 后续 10 日走势 | 累计收益 |")
    lines.append(f"|---|----------|--------|----------------|----------|")
    for h in [1, 5, 10]:
        hd = result.get("horizons", {}).get(h, {})
        if hd and hd.get("cases"):
            cases = hd["cases"]
            for i, case in enumerate(cases[:5]):
                direction = case.get("direction", "?")
                ret = case.get("followup_return", 0)
                sim = case.get("similarity", 0)
                lines.append(f"| {i+1} | {case['start_date']} | {sim:.3f} | {direction} | {ret:+.2f}% |")
            break

    lines.append("")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def render_json(ts_code: str, result: dict) -> str:
    """渲染 JSON 格式。"""
    output = {
        "ts_code": ts_code,
        "name": build_stock_name(ts_code, result),
        "status": result.get("status", "ok"),
        "message": result.get("message", ""),
        "window_start": result.get("window_start", ""),
        "window_end": result.get("window_end", ""),
        "lookback_period": result.get("lookback_period", "3y"),
        "avg_similarity": result.get("avg_similarity", 0),
        "horizons": result.get("horizons", {}),
        "disclaimer": DISCLAIMER,
    }
    return json.dumps(output, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(
        description="技术预判 — 历史相似走势回测 + 概率预测",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s 002600.SZ
  %(prog)s 002600.SZ --horizon 5d --top-k 15
  %(prog)s 300724.SZ --lookback 5y --output json
        """,
    )
    parser.add_argument("code", help="A 股代码，如 002600.SZ")
    parser.add_argument("--horizon", default=None,
                        help="预测周期: 1d|5d|10d (默认三档全出)")
    parser.add_argument("--top-k", type=int, default=10, help="相似案例数量 (default: 10)")
    parser.add_argument("--lookback", default="3y", choices=["1y", "3y", "5y"],
                        help="历史检索范围 (default: 3y)")
    parser.add_argument("--window", type=int, default=20,
                        help="近期匹配窗口长度，交易日 (default: 20)")
    parser.add_argument("--threshold", type=float, default=2.0,
                        help="涨跌分类阈值 %% (default: 2.0)")
    parser.add_argument("--temperature", type=float, default=0.10,
                        help="softmax 温度参数，越小权重越集中 (default: 0.10)")
    parser.add_argument("--similarity", default="pearson_volume_hamming",
                        choices=["pearson", "pearson_volume", "pearson_volume_hamming"],
                        help="相似度度量方法 (default: pearson_volume_hamming)")
    parser.add_argument("--output", default="markdown",
                        choices=["table", "json", "markdown"],
                        help="输出格式 (default: markdown)")
    parser.add_argument("--no-stock-name", action="store_true",
                        help="不获取股票名称（节省一次 API 调用）")

    args = parser.parse_args()

    # 解析 horizon
    horizon_days = None
    if args.horizon:
        h = args.horizon.lower().replace("d", "")
        if h in ("1", "5", "10"):
            horizon_days = [int(h)]
        else:
            print(f"错误: 不支持的 horizon '{args.horizon}'，可选: 1d, 5d, 10d", file=sys.stderr)
            sys.exit(1)

    # 执行预测
    result = predict(
        ts_code=args.code,
        lookback=args.lookback,
        window=args.window,
        top_k=args.top_k,
        threshold=args.threshold,
        temperature=args.temperature,
        similarity_method=args.similarity,
    )

    # 渲染输出
    if args.output == "json":
        output = render_json(args.code, result)
    else:
        output = render_markdown(args.code, result)

    # 输出
    out_path = None
    if args.output and args.output.startswith("/"):
        out_path = args.output

    if out_path:
        Path(out_path).write_text(output, encoding="utf-8")
        print(f"输出已写入: {out_path}")
    else:
        print(output)


if __name__ == "__main__":
    main()
