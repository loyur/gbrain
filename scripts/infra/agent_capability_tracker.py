#!/usr/bin/env python3
"""
Agent 能力画像追踪模块

记录各 agent 任务执行情况，为智能路由提供数据基础。

数据表:
    task_records    — 单次任务记录
    agent_daily_stats — agent 每日聚合统计

使用方式:
    # 记录一次任务完成
    python3 scripts/infra/agent_capability_tracker.py record \
        --agent zhangliang --type code --status completed --duration 360

    # 打印能力报告
    python3 scripts/infra/agent_capability_tracker.py report --days 30
"""

import argparse
import json
import random
import sqlite3
import sys
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

VALID_AGENTS = {"xiangyu", "zhangliang", "baiqi", "zhangjuzheng"}
VALID_TASK_TYPES = {"code", "execution", "review", "research", "wiki", "cron"}
VALID_STATUSES = {"completed", "failed", "timeout"}
VALID_VERDICTS = {"block", "clear", "fail", "note", "pass", "pass-with-note", "risk"}

# 数据库路径
WORKSPACE = Path(__file__).resolve().parent.parent.parent
DB_PATH = WORKSPACE / "state" / "agent_metrics.db"

# ---------------------------------------------------------------------------
# 数据库初始化
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_records (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id         TEXT    NOT NULL UNIQUE,
    agent_id        TEXT    NOT NULL,
    task_type       TEXT    NOT NULL,
    task_summary    TEXT    DEFAULT '',
    status          TEXT    NOT NULL CHECK(status IN ('completed','failed','timeout')),
    duration_sec    REAL    DEFAULT 0,
    verdict         TEXT    CHECK(verdict IS NULL OR verdict IN ('pass','pass-with-note','clear','note','risk','block','fail')),
    created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    completed_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS agent_daily_stats (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id        TEXT    NOT NULL,
    date            TEXT    NOT NULL,
    task_count      INTEGER DEFAULT 0,
    success_count   INTEGER DEFAULT 0,
    avg_duration_sec REAL   DEFAULT 0,
    task_types      TEXT    DEFAULT '{}',
    UNIQUE(agent_id, date)
);

CREATE INDEX IF NOT EXISTS idx_task_records_agent   ON task_records(agent_id);
CREATE INDEX IF NOT EXISTS idx_task_records_type    ON task_records(task_type);
CREATE INDEX IF NOT EXISTS idx_task_records_created ON task_records(created_at);
CREATE INDEX IF NOT EXISTS idx_daily_stats_date     ON agent_daily_stats(date);
"""


def get_db() -> sqlite3.Connection:
    """获取数据库连接，自动创建表。"""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    ensure_verdict_schema(conn)
    conn.commit()
    return conn


def ensure_verdict_schema(conn: sqlite3.Connection) -> None:
    """Rebuild task_records when an older CHECK constraint rejects new Baiqi outcomes."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='task_records'"
    ).fetchone()
    sql = row[0] if row else ""
    if "clear" in sql and "block" in sql and "risk" in sql and "verdict IS NULL" in sql:
        return

    conn.execute("ALTER TABLE task_records RENAME TO task_records_old")
    conn.execute("DROP INDEX IF EXISTS idx_task_records_agent")
    conn.execute("DROP INDEX IF EXISTS idx_task_records_type")
    conn.execute("DROP INDEX IF EXISTS idx_task_records_created")
    conn.executescript(SCHEMA)
    conn.execute(
        """
        INSERT OR IGNORE INTO task_records (
            id, task_id, agent_id, task_type, task_summary, status,
            duration_sec, verdict, created_at, completed_at
        )
        SELECT
            id, task_id, agent_id, task_type, task_summary, status,
            duration_sec,
            CASE
                WHEN verdict IN ('pass','pass-with-note','clear','note','risk','block','fail') THEN verdict
                ELSE NULL
            END,
            created_at, completed_at
        FROM task_records_old
        """
    )
    conn.execute("DROP TABLE task_records_old")


# ---------------------------------------------------------------------------
# 核心接口
# ---------------------------------------------------------------------------

def record_task_completion(
    agent_id: str,
    task_type: str,
    task_summary: str = "",
    status: str = "completed",
    duration_sec: float = 0,
    verdict: Optional[str] = None,
) -> int:
    """
    记录一次任务完成。

    Args:
        agent_id:    xiangyu / zhangliang / baiqi / zhangjuzheng
        task_type:   code / execution / review / research / wiki / cron
        task_summary: 任务简述
        status:      completed / failed / timeout
        duration_sec: 耗时（秒）
        verdict:     pass / pass-with-note / clear / note / risk / block / fail

    Returns:
        插入记录的 id
    """
    if agent_id not in VALID_AGENTS:
        raise ValueError(f"无效 agent_id: {agent_id}，可选: {VALID_AGENTS}")
    if task_type not in VALID_TASK_TYPES:
        raise ValueError(f"无效 task_type: {task_type}，可选: {VALID_TASK_TYPES}")
    if status not in VALID_STATUSES:
        raise ValueError(f"无效 status: {status}，可选: {VALID_STATUSES}")
    if verdict is not None and verdict not in VALID_VERDICTS:
        raise ValueError(f"无效 verdict: {verdict}，可选: {VALID_VERDICTS}")

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    suffix = format(random.randint(0, 9999), '04d')
    task_id = f"{agent_id}_{task_type}_{now.replace(' ', 'T').replace(':', '-')}_{suffix}"

    conn = get_db()
    try:
        cur = conn.execute(
            """INSERT INTO task_records (task_id, agent_id, task_type, task_summary,
               status, duration_sec, verdict, created_at, completed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (task_id, agent_id, task_type, task_summary, status,
             duration_sec, verdict, now, now),
        )
        record_id = cur.lastrowid

        # 更新日聚合
        today = date.today().isoformat()
        _upsert_daily_stats(conn, agent_id, today, status)

        conn.commit()
        return record_id
    finally:
        conn.close()


def _upsert_daily_stats(conn: sqlite3.Connection, agent_id: str, date_str: str, status: str):
    """更新 agent_daily_stats，保留已有的 task_types 值。"""
    success = 1 if status == "completed" else 0

    conn.execute(
        """INSERT INTO agent_daily_stats (agent_id, date, task_count, success_count, avg_duration_sec, task_types)
           VALUES (?, ?, 1, ?, 0, '{}')
           ON CONFLICT(agent_id, date) DO UPDATE SET
               task_count = task_count + 1,
               success_count = success_count + excluded.success_count""",
        (agent_id, date_str, success),
    )

    # 更新 avg_duration_sec（实时聚合）
    avg_dur = conn.execute(
        """SELECT COALESCE(AVG(duration_sec), 0)
           FROM task_records
           WHERE agent_id=? AND date(completed_at)=?""",
        (agent_id, date_str),
    ).fetchone()[0]

    # 更新 task_types（实时聚合）
    type_rows = conn.execute(
        """SELECT task_type, COUNT(*)
           FROM task_records
           WHERE agent_id=? AND date(completed_at)=?
           GROUP BY task_type""",
        (agent_id, date_str),
    ).fetchall()
    task_types_json = json.dumps(dict(type_rows), ensure_ascii=False)

    conn.execute(
        """UPDATE agent_daily_stats
           SET avg_duration_sec = ?, task_types = ?
           WHERE agent_id = ? AND date = ?""",
        (avg_dur, task_types_json, agent_id, date_str),
    )


def get_agent_stats(agent_id: str, days: int = 30) -> dict:
    """
    获取指定 agent 近 N 天的统计。

    Returns:
        {
            "agent_id": str,
            "period_days": int,
            "total_tasks": int,
            "success_count": int,
            "success_rate": float,
            "avg_duration_sec": float,
            "by_type": {task_type: count, ...}
        }
    """
    if agent_id not in VALID_AGENTS:
        raise ValueError(f"无效 agent_id: {agent_id}，可选: {VALID_AGENTS}")

    since = (date.today() - timedelta(days=days)).isoformat()

    conn = get_db()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM task_records WHERE agent_id=? AND date(completed_at) >= ?",
            (agent_id, since),
        ).fetchone()[0]

        success = conn.execute(
            "SELECT COUNT(*) FROM task_records WHERE agent_id=? AND date(completed_at) >= ? AND status='completed'",
            (agent_id, since),
        ).fetchone()[0]

        avg_dur = conn.execute(
            "SELECT COALESCE(AVG(duration_sec), 0) FROM task_records WHERE agent_id=? AND date(completed_at) >= ?",
            (agent_id, since),
        ).fetchone()[0]

        by_type = {}
        rows = conn.execute(
            "SELECT task_type, COUNT(*) FROM task_records WHERE agent_id=? AND date(completed_at) >= ? GROUP BY task_type",
            (agent_id, since),
        ).fetchall()
        for ttype, cnt in rows:
            by_type[ttype] = cnt

        return {
            "agent_id": agent_id,
            "period_days": days,
            "total_tasks": total,
            "success_count": success,
            "success_rate": round(success / total, 3) if total > 0 else 0.0,
            "avg_duration_sec": round(avg_dur, 1),
            "by_type": by_type,
        }
    finally:
        conn.close()


def get_capability_report(days: int = 30) -> list[dict]:
    """
    返回所有 agent 的能力画像摘要。
    """
    since = (date.today() - timedelta(days=days)).isoformat()
    conn = get_db()
    try:
        rows = conn.execute(
            """SELECT agent_id,
                      COUNT(*) AS total,
                      SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS success,
                      ROUND(COALESCE(AVG(duration_sec), 0), 1) AS avg_dur
               FROM task_records
               WHERE date(completed_at) >= ?
               GROUP BY agent_id
               ORDER BY total DESC""",
            (since,),
        ).fetchall()

        report = []
        for agent, total, success, avg_dur in rows:
            by_type = {}
            type_rows = conn.execute(
                """SELECT task_type, COUNT(*), SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END)
                   FROM task_records
                   WHERE agent_id=? AND date(completed_at) >= ?
                   GROUP BY task_type""",
                (agent, since),
            ).fetchall()
            for ttype, t_cnt, s_cnt in type_rows:
                by_type[ttype] = {"total": t_cnt, "success": s_cnt, "rate": round(s_cnt / t_cnt, 3) if t_cnt > 0 else 0}

            report.append({
                "agent_id": agent,
                "total_tasks": total,
                "success_count": success,
                "success_rate": round(success / total, 3) if total > 0 else 0.0,
                "avg_duration_sec": avg_dur,
                "by_type": by_type,
            })

        return report
    finally:
        conn.close()


def get_best_agent_for_task(task_type: str) -> Optional[dict]:
    """
    根据历史成功率推荐最适合执行某种任务类型的 agent。

    规则: 成功率最高者优先；成功率相同时按完成任务数降序。

    Returns:
        {"agent_id": str, "success_rate": float, "task_count": int} or None
    """
    if task_type not in VALID_TASK_TYPES:
        raise ValueError(f"无效 task_type: {task_type}，可选: {VALID_TASK_TYPES}")

    conn = get_db()
    try:
        row = conn.execute(
            """SELECT agent_id,
                      COUNT(*) AS cnt,
                      SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS rate
               FROM task_records
               WHERE task_type = ?
               GROUP BY agent_id
               ORDER BY rate DESC, cnt DESC
               LIMIT 1""",
            (task_type,),
        ).fetchone()

        if row is None:
            return None

        return {
            "agent_id": row[0],
            "success_rate": round(row[2], 3),
            "task_count": row[1],
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def cmd_record(args):
    """CLI: 记录任务完成。"""
    record_id = record_task_completion(
        agent_id=args.agent,
        task_type=args.type,
        task_summary=args.summary or "",
        status=args.status,
        duration_sec=args.duration,
        verdict=args.verdict,
    )
    print(f"✓ 已记录 (id={record_id})  agent={args.agent}  type={args.type}  status={args.status}")


def cmd_report(args):
    """CLI: 打印能力报告。"""
    report = get_capability_report(days=args.days)
    if not report:
        print("暂无数据。")
        return

    print(f"\n{'='*70}")
    print(f"  Agent 能力画像报告（近 {args.days} 天）")
    print(f"{'='*70}\n")

    for r in report:
        bar_len = 20
        filled = int(r["success_rate"] * bar_len)
        bar = "█" * filled + "░" * (bar_len - filled)

        print(f"  {r['agent_id']}")
        print(f"    成功率: {bar} {r['success_rate']*100:.1f}%")
        print(f"    任务数: {r['total_tasks']} (成功 {r['success_count']})  平均耗时: {r['avg_duration_sec']}s")
        if r["by_type"]:
            print(f"    类型分布:")
            for ttype, info in sorted(r["by_type"].items()):
                print(f"      {ttype:<12} {info['total']}次  成功率 {info['rate']*100:.0f}%")
        print()


def cmd_best(args):
    """CLI: 获取最适合某任务的 agent。"""
    result = get_best_agent_for_task(args.type)
    if result is None:
        print(f"暂无 {args.type} 类型的历史数据。")
        return
    print(f"最适合 {args.type} 的 agent: {result['agent_id']}")
    print(f"  成功率: {result['success_rate']*100:.1f}%  历史任务数: {result['task_count']}")


def cmd_stats(args):
    """CLI: 获取单个 agent 统计。"""
    stats = get_agent_stats(args.agent, days=args.days)
    print(f"\n  {stats['agent_id']} 近 {stats['period_days']} 天统计")
    print(f"  总任务: {stats['total_tasks']}  成功: {stats['success_count']}  成功率: {stats['success_rate']*100:.1f}%")
    print(f"  平均耗时: {stats['avg_duration_sec']}s")
    if stats["by_type"]:
        print(f"  类型分布: {json.dumps(stats['by_type'], ensure_ascii=False)}")


def main():
    parser = argparse.ArgumentParser(description="Agent 能力画像追踪")
    sub = parser.add_subparsers(dest="command", required=True)

    # record
    p_record = sub.add_parser("record", help="记录一次任务完成")
    p_record.add_argument("--agent", required=True, choices=sorted(VALID_AGENTS))
    p_record.add_argument("--type", required=True, choices=sorted(VALID_TASK_TYPES), dest="type")
    p_record.add_argument("--status", default="completed", choices=sorted(VALID_STATUSES))
    p_record.add_argument("--duration", type=float, default=0, help="耗时（秒）")
    p_record.add_argument("--verdict", choices=sorted(VALID_VERDICTS), default=None)
    p_record.add_argument("--summary", default="", help="任务简述")

    # report
    p_report = sub.add_parser("report", help="打印能力报告")
    p_report.add_argument("--days", type=int, default=30)

    # best
    p_best = sub.add_parser("best", help="获取最适合某任务的 agent")
    p_best.add_argument("--type", required=True, choices=sorted(VALID_TASK_TYPES), dest="type")

    # stats
    p_stats = sub.add_parser("stats", help="获取单个 agent 统计")
    p_stats.add_argument("--agent", required=True, choices=sorted(VALID_AGENTS))
    p_stats.add_argument("--days", type=int, default=30)

    args = parser.parse_args()

    if args.command == "record":
        cmd_record(args)
    elif args.command == "report":
        cmd_report(args)
    elif args.command == "best":
        cmd_best(args)
    elif args.command == "stats":
        cmd_stats(args)


if __name__ == "__main__":
    main()
