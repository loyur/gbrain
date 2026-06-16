#!/usr/bin/env python3
"""SupremeFormless data — 独立入口：打印数据源状态。

Usage: python -m skills.SupremeFormless.data
"""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))


def main() -> None:
    from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url

    ensure_project_paths()

    print("SupremeFormless Data")
    try:
        import psycopg
        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT source, COUNT(*), MAX(pub_date) FROM news_data GROUP BY source ORDER BY source")
                for row in cur.fetchall():
                    print(f"  {row[0]}: {row[1]} articles, latest {row[2]}")
    except Exception as e:
        print(f"  DB error: {e}")


if __name__ == "__main__":
    main()
