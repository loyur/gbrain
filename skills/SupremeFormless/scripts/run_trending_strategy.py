#!/usr/bin/env python3
"""
趋势策略 dry-run：读取当日 trending 候选，输出买入/卖出信号 JSON。
供 send_trading_plan_preview.py 调用。

输出格式：
{
  "market_regime": {"allowed": true, "regime": "...", "action": "...", "reason": "..."},
  "buy_candidates": [{"ts_code": "...", "name": "...", "trend_score": 86.3}, ...],
  "sell_candidates": [...],
  "buy_enqueued": [...],
  "buy_skipped": [...]
}
"""
import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

DXWX_ROOT = Path(__file__).resolve().parents[1]
TRENDING_LOG_DIR = DXWX_ROOT / "logs" / "supremeformless"

# 分数门槛
MIN_SCORE = 80


def find_latest_trending_log(trade_date: str):
    """找到最近的 trending 日志文件（优先当日，回溯最多5天）"""
    d = date.fromisoformat(trade_date)
    for i in range(6):
        check_date = (d - timedelta(days=i)).strftime("%Y-%m-%d")
        log_path = TRENDING_LOG_DIR / f"{check_date}.json"
        if log_path.exists():
            try:
                data = json.loads(log_path.read_text())
                return data
            except Exception:
                continue
    return None


def build_output(trade_date: str) -> dict:
    log_data = find_latest_trending_log(trade_date)
    if log_data is None:
        return {
            "market_regime": {"allowed": True, "regime": "unknown", "action": "观望", "reason": "无 trending 数据"},
            "buy_candidates": [],
            "sell_candidates": [],
            "buy_enqueued": [],
            "buy_skipped": [],
        }

    candidates = log_data.get("candidates", [])
    log_date = log_data.get("trade_date", trade_date)

    # 过滤：score >= MIN_SCORE
    filtered = [c for c in candidates if c.get("score", 0) >= MIN_SCORE]

    # 跳过的（分数不够的）
    skipped = [
        {"ts_code": c["ts_code"], "name": c.get("name", c["ts_code"]), "reason": f"分数 {c.get('score', 0):.1f} < {MIN_SCORE}"}
        for c in candidates
        if c.get("score", 0) < MIN_SCORE
    ]

    # 构造 buy_candidates
    buy_candidates = []
    for c in filtered:
        buy_candidates.append({
            "ts_code": c["ts_code"],
            "name": c.get("name", c["ts_code"]),
            "trend_score": c.get("score"),
            "matched_theme": c.get("matched_theme", ""),
            "pool_tier": c.get("pool_tier", ""),
            "entry_readiness": c.get("entry_readiness", ""),
            "action_hint": c.get("action_hint", ""),
            "industry": c.get("industry", ""),
        })

    # 市场环境（简化：基于候选数量判断）
    count = len(buy_candidates)
    if count >= 5:
        regime = "活跃"
        action = "可择优布局"
        reason = f"合格候选 {count} 只，市场机会充足"
    elif count >= 1:
        regime = "一般"
        action = "精选少量"
        reason = f"合格候选仅 {count} 只，谨慎参与"
    else:
        regime = "低迷"
        action = "观望"
        reason = f"无合格候选（门槛 {MIN_SCORE} 分），等待市场好转"

    return {
        "market_regime": {
            "allowed": count > 0,
            "regime": regime,
            "action": action,
            "reason": reason,
            "data_date": log_date,
        },
        "buy_candidates": buy_candidates,
        "sell_candidates": [],  # 卖出信号由其他模块产生
        "buy_enqueued": [],
        "buy_skipped": skipped,
    }


def main():
    parser = argparse.ArgumentParser(description="趋势策略 dry-run")
    parser.add_argument("--dry-run", action="store_true", help="干跑模式（输出 JSON）")
    parser.add_argument("--as-of-date", type=str, default=date.today().strftime("%Y-%m-%d"),
                        help="策略日期 (YYYY-MM-DD)")
    args = parser.parse_args()

    output = build_output(args.as_of_date)
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
