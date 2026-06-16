#!/usr/bin/env python3
"""SupremeFormless core — 独立入口：打印配置摘要与数据库连通性。

Usage: python -m skills.SupremeFormless.core
"""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))


def main() -> None:
    from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url, load_project_env

    ensure_project_paths()
    env = load_project_env()

    print("SupremeFormless Core")
    print(f"  workspace: {WORKSPACE}")
    db_url = get_db_url()
    safe_url = db_url.replace(db_url.split("@")[0].split("//")[-1], "***") if "@" in db_url else db_url
    print(f"  db_url: {safe_url}")

    try:
        import psycopg
        with psycopg.connect(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM sf.live_trading_pool")
                pool = cur.fetchone()[0]
                cur.execute(
                    "SELECT COUNT(*) FROM public.portfolio_holding "
                    "WHERE COALESCE(status, 'active') = 'active' AND COALESCE(shares, 0) > 0"
                )
                holdings = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM public.pool_recommend WHERE active = TRUE")
                recommends = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM public.pool_candidate WHERE active = TRUE")
                candidates = cur.fetchone()[0]
        print(f"  sf.live_trading_pool: {pool} rows")
        print(f"  public.portfolio_holding (active): {holdings} rows")
        print(f"  public.pool_recommend (active): {recommends} rows")
        print(f"  public.pool_candidate (active): {candidates} rows")
    except Exception as e:
        print(f"  DB error: {e}")

    print(f"  env keys: {sorted(env.keys())}")


if __name__ == "__main__":
    main()
