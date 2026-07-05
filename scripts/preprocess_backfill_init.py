#!/usr/bin/env python3
"""一次性清理脚本：为历史积压回填做准备。

清理 state/preprocess_queue.db 里的历史包袱：
  - status='running'（僵尸，进程被 kill 后留下）→ 删除
  - status='failed'（会被无限重试拖慢每批）→ 删除
  - status='success'（二级幂等防线）→ 保留

清理后这些 msg_id 会重新从 PG 被拉取（因为 PG 的 llm_preprocess IS NULL 才是主过滤），
重新走一遍正常流程。安全可逆——最坏情况只是某些条目被重新处理一次。

用法:
    python3 scripts/preprocess_backfill_init.py            # 干跑，只打印
    python3 scripts/preprocess_backfill_init.py --execute  # 实际执行清理
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

QUEUE_DB = Path(__file__).resolve().parent.parent / "state" / "preprocess_queue.db"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="实际执行删除（默认干跑）")
    parser.add_argument("--queue-db", type=Path, default=QUEUE_DB, help="覆盖 queue.db 路径")
    args = parser.parse_args()

    if not args.queue_db.exists():
        print(f"ERROR: queue.db 不存在: {args.queue_db}", file=sys.stderr)
        sys.exit(1)

    # 先干跑统计（只读）
    ro = sqlite3.connect(f"file:{args.queue_db}?mode=ro", uri=True)
    before = dict(ro.execute("SELECT status, count(*) FROM preprocess_queue GROUP BY status").fetchall())
    running = ro.execute("SELECT count(*) FROM preprocess_queue WHERE status='running'").fetchone()[0]
    failed = ro.execute("SELECT count(*) FROM preprocess_queue WHERE status='failed'").fetchone()[0]
    success = ro.execute("SELECT count(*) FROM preprocess_queue WHERE status='success'").fetchone()[0]
    ro.close()

    print(f"queue.db: {args.queue_db}")
    print(f"清理前状态分布: {before}")
    print(f"  running (僵尸): {running}  → 将删除")
    print(f"  failed  (重试包袱): {failed}  → 将删除")
    print(f"  success (保留): {success}")
    print()

    if not args.execute:
        print("干跑模式（--execute 实际执行）")
        return

    # 实际执行
    conn = sqlite3.connect(str(args.queue_db))
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM preprocess_queue WHERE status IN ('running', 'failed')")
        deleted = cur.rowcount
        conn.commit()
        after = dict(conn.execute("SELECT status, count(*) FROM preprocess_queue GROUP BY status").fetchall())
        print(f"已删除 {deleted} 行 (running + failed)")
        print(f"清理后状态分布: {after}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
