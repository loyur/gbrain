#!/usr/bin/env python3
"""SupremeFormless scoring — 独立入口：触发四池全量评分。

Usage: python -m skills.SupremeFormless.scoring [--pool recommend|candidate|portfolio|live|all]
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

WORKSPACE = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))


def _tomorrow_is_trading_day() -> bool:
    tomorrow = date.today() + timedelta(days=1)
    if tomorrow.weekday() >= 5:
        return False
    try:
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
        rows = call_tushare(
            "trade_cal", exchange="SSE",
            start_date=tomorrow.strftime("%Y%m%d"),
            end_date=tomorrow.strftime("%Y%m%d"),
        )
        if rows:
            is_open = str(rows[0].get("is_open", 1)).strip().lower() not in {"0", "false", "no", "n", ""}
            if not is_open:
                return False
    except Exception:
        pass
    return True


def _display_pool(argv: list[str]) -> str:
    if "--pool" in argv:
        idx = argv.index("--pool")
        if idx + 1 < len(argv):
            return argv[idx + 1]
    for arg in argv:
        if not arg.startswith("-"):
            return arg
    return "all"


def main() -> None:
    if not _tomorrow_is_trading_day():
        print("⏭️ 明天非交易日，跳过评分调池")
        return

    from skills.SupremeFormless.core.settings import ensure_project_paths

    ensure_project_paths()

    pool = _display_pool(sys.argv[1:])
    print(f"SupremeFormless Scoring — pool={pool}")
    print("  entry: skills.SupremeFormless.scoring.pool.batch_score_promote")

    from skills.SupremeFormless.scoring.pool.batch_score_promote import main as score_main

    score_main()


if __name__ == "__main__":
    main()
