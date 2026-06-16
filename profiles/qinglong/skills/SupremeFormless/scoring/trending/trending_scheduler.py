#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""趋势评分调度入口（供 cron / runner 调用）。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT.parent))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.scoring.trending.trend_signals import batch_generate_signals
from skills.SupremeFormless.scoring.trending.trending_score import (
    ensure_pattern_score_schema,
    score_stock_pool,
    sync_trending_scores_to_stock_score,
    top_candidates,
    upsert_pattern_score_records,
)

LOG_DIR = Path(__file__).resolve().parents[1] / "logs" / "trending"


def _normalize_stock_code(code: str) -> str:
    text = code.strip().upper()
    if "." in text:
        return text
    if len(text) == 6 and text.isdigit():
        suffix = "SH" if text.startswith(("5", "6", "9")) else "SZ"
        return f"{text}.{suffix}"
    return text


def run(
    as_of_date: date | None = None,
    lookback_days: int = 60,
    min_history: int = 20,
    candidate_threshold: float = 70.0,
    stock_codes: list[str] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    trade_date = as_of_date or date.today()
    normalized_codes = [_normalize_stock_code(code) for code in stock_codes or []]
    results = score_stock_pool(
        lookback_days=lookback_days,
        min_history=min_history,
        as_of_date=trade_date,
        stock_codes=normalized_codes or None,
    )
    signals = batch_generate_signals(results)
    candidates = top_candidates(results, threshold=candidate_threshold)

    items_saved = 0
    items_synced = 0
    if persist:
        with psycopg.connect(get_db_url()) as conn:
            ensure_pattern_score_schema(conn)
            items_saved = upsert_pattern_score_records(conn, results, trade_date=trade_date)
            items_synced = sync_trending_scores_to_stock_score(conn, results, trade_date=trade_date)

    payload = {
        "trade_date": trade_date.isoformat(),
        "generated_at": date.today().isoformat(),
        "scope": normalized_codes or "active_pool",
        "total_scored": len(results),
        "items_crawled": len(results),
        "items_saved": items_saved,
        "items_synced": items_synced,
        "candidate_threshold": candidate_threshold,
        "candidates": [
            {
                "ts_code": r.ts_code,
                "name": r.name,
                "score": r.score,
                "momentum_5d": r.momentum_5d,
                "momentum_10d": r.momentum_10d,
                "momentum_20d": r.momentum_20d,
                "trend_strength": r.trend_strength,
            }
            for r in candidates
        ],
        "signals": [
            {
                "ts_code": s.ts_code,
                "name": s.name,
                "signal": s.signal,
                "score": s.score,
                "reason": s.reason,
            }
            for s in signals
        ],
        "status": "success",
        "note": f"trade_date={trade_date.isoformat()} scope={normalized_codes or 'active_pool'}",
    }

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    suffix = normalized_codes[0] if len(normalized_codes) == 1 else "all"
    out_path = LOG_DIR / f"{trade_date.isoformat()}_{suffix}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="趋势评分调度入口")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--stock-code", type=str, help="单只股票，例如 300723.SZ")
    scope.add_argument("--all", action="store_true", help="对 active pool 全量评分")
    parser.add_argument("--as-of-date", type=str, default=date.today().isoformat(), help="评分日期 YYYY-MM-DD")
    parser.add_argument("--lookback-days", type=int, default=60, help="回看天数")
    parser.add_argument("--min-history", type=int, default=20, help="最少历史样本数")
    parser.add_argument("--candidate-threshold", type=float, default=70.0, help="候选分数阈值")
    parser.add_argument("--dry-run", action="store_true", help="仅计算，不写库")
    return parser


def run_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = _build_parser()
    args = parser.parse_args(argv)
    stock_codes = [_normalize_stock_code(args.stock_code)] if args.stock_code else None
    return run(
        as_of_date=date.fromisoformat(args.as_of_date),
        lookback_days=args.lookback_days,
        min_history=args.min_history,
        candidate_threshold=args.candidate_threshold,
        stock_codes=stock_codes,
        persist=not args.dry_run,
    )


def main() -> int:
    payload = run_cli()
    print(
        f"✅ trending done: trade_date={payload['trade_date']}, "
        f"scored={payload['total_scored']}, saved={payload['items_saved']}, "
        f"synced={payload['items_synced']}, "
        f"candidates={len(payload['candidates'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
