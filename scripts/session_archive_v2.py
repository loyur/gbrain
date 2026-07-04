#!/usr/bin/env python3
"""session_archive_v2.py — Write completed sessions from state.db into gbrain hermes-session pages.

Replaces the old session_archive_weekly.py which relied on the removed
~/.hermes/agents/*/sessions/*.jsonl file structure. The new Hermes stores
all sessions in ~/.hermes/state.db (SQLite).

Usage:
  python3 scripts/session_archive_v2.py --dry-run
  python3 scripts/session_archive_v2.py
  python3 scripts/session_archive_v2.py --older-than 7 --limit 10
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

WORKSPACE = Path.home() / ".hermes"
STATE_DB = WORKSPACE / "state.db"
RAW_DIR = WORKSPACE / "skills/rainevo/memory/macraw/ai/raw/hermes-session"
LEDGER_FILE = WORKSPACE / "state/session_archive/ledger.jsonl"
LOG_DIR = WORKSPACE / "logs/session_archive"
CST = timezone(timedelta(hours=8))

@dataclass
class SessionInfo:
    session_id: str
    source: str
    title: str
    started_at: float
    ended_at: float | None
    message_count: int
    input_tokens: int
    output_tokens: int
    end_reason: str | None
    first_user_msg: str = ""
    assistant_summary: str = ""


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Archive completed sessions to gbrain hermes-session pages")
    p.add_argument("--dry-run", action="store_true", help="Print candidates without writing")
    p.add_argument("--older-than", type=int, default=4, help="Archive sessions older than N days (default: 4)")
    p.add_argument("--limit", type=int, default=0, help="Max sessions to archive (0 = unlimited)")
    p.add_argument("--db", type=str, default=str(STATE_DB), help=f"SQLite db path (default: {STATE_DB})")
    return p.parse_args()


def load_ledger() -> set[str]:
    """Return set of already-archived session IDs."""
    archived: set[str] = set()
    if LEDGER_FILE.exists():
        with LEDGER_FILE.open("r") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    archived.add(row.get("session_id", ""))
                except json.JSONDecodeError:
                    continue
    return archived


def write_ledger(session_id: str) -> None:
    """Record a session as archived."""
    LEDGER_FILE.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "session_id": session_id,
        "archived_at": time.time(),
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    with LEDGER_FILE.open("a") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def query_sessions(db_path: Path, older_than_days: int, limit: int) -> list[SessionInfo]:
    """Query completed sessions from state.db older than N days."""
    if not db_path.exists():
        print(f"[ERROR] DB not found: {db_path}", file=sys.stderr)
        sys.exit(1)
    archived = load_ledger()
    cutoff = time.time() - older_than_days * 86400

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    rows = cur.execute(
        """
        SELECT id, source, title, started_at, ended_at, message_count,
               input_tokens, output_tokens, end_reason
        FROM sessions
        WHERE ended_at IS NOT NULL
          AND ended_at < ?
          AND archived = 0
          AND (handoff_state IS NULL OR handoff_state NOT IN ('pending', 'active'))
        ORDER BY ended_at DESC
        """, (cutoff,)
    ).fetchall()

    results: list[SessionInfo] = []
    for row in rows:
        sid = row["id"] or ""
        if sid in archived:
            continue
        # Get first user message and assistant summary
        first_user = ""
        assistant_summary = ""
        try:
            msg_cur = conn.execute(
                "SELECT role, content FROM messages WHERE session_id = ? AND active = 1 ORDER BY timestamp ASC",
                (sid,)
            )
            for msg in msg_cur:
                text = msg["content"] or ""
                if msg["role"] == "user" and not first_user:
                    first_user = text[:900] if len(text) > 900 else text
                elif msg["role"] == "assistant" and text:
                    # Keep last assistant message as summary
                    assistant_summary = text[:700] if len(text) > 700 else text
        except Exception:
            pass

        results.append(SessionInfo(
            session_id=sid,
            source=row["source"] or "",
            title=row["title"] or "",
            started_at=row["started_at"] or 0,
            ended_at=row["ended_at"] or 0,
            message_count=row["message_count"] or 0,
            input_tokens=row["input_tokens"] or 0,
            output_tokens=row["output_tokens"] or 0,
            end_reason=row["end_reason"] or "",
            first_user_msg=first_user,
            assistant_summary=assistant_summary,
        ))
        if limit and len(results) >= limit:
            break

    conn.close()
    return results


def ts_to_date(ts: float | None) -> str:
    """Convert Unix timestamp to YYYY-MM-DD."""
    if ts is None or ts == 0:
        return "unknown"
    return datetime.fromtimestamp(ts, tz=CST).strftime("%Y-%m-%d")


def ts_to_datetime(ts: float | None) -> str:
    """Convert Unix timestamp to YYYY-MM-DD HH:MM:SS."""
    if ts is None or ts == 0:
        return "unknown"
    return datetime.fromtimestamp(ts, tz=CST).strftime("%Y-%m-%d %H:%M:%S")


def safe_text(text: str, max_len: int = 500) -> str:
    text = text.replace("\r", "").replace("```", "'''")
    if len(text) > max_len:
        return text[:max_len-3] + "..."
    return text


# UUID / timestamp-like session ids that carry no readable topic
_UUIDISH_RE = re.compile(r"^[0-9a-f]{6,}|^\d{8}_\d{6,}|^\d{14,}")


def _derive_topic(session: SessionInfo) -> str:
    """Pick a human-readable topic for the session.

    Order: title (if meaningful) → first_user_msg首句 → assistant_summary首句 → session_id。
    避免直接拿 UUID/timestamp 当标题，导致文件名不可读。
    """
    title = (session.title or "").strip()
    if title and not _UUIDISH_RE.match(title):
        return title
    # title 为空或 UUID-like：从首条用户消息提取首句作为主题
    for candidate in (session.first_user_msg, session.assistant_summary):
        candidate = (candidate or "").strip()
        if not candidate:
            continue
        # 去掉 markdown/指令噪声，取首个自然句
        first_sentence = re.split(r"[。\n！？!?]", candidate, 1)[0].strip()
        first_sentence = re.sub(r"^[/\-*#\s]+", "", first_sentence)  # 去行首 markdown 标记
        if len(first_sentence) >= 4:
            return first_sentence[:60]
    return title or session.session_id


def render_page(session: SessionInfo, batch_ts: str) -> str:
    """Render a single session as a hermes-session markdown page."""
    date_str = ts_to_date(session.ended_at)
    slug_date = date_str.replace("-", "")
    topic = _derive_topic(session)
    safe_title = topic.replace("/", "-").replace(" ", "_")[:60] or f"Session_{slug_date}"
    slug = f"ai/raw/hermes-session/{date_str}/{slug_date}_{safe_title}"

    source_display = session.source or "unknown"
    started = ts_to_datetime(session.started_at)
    ended = ts_to_datetime(session.ended_at)
    duration_m = (session.ended_at - session.started_at) / 60 if session.ended_at and session.started_at else 0

    lines = [
        "---",
        f'title: \"Session Archive {date_str} — {safe_text(topic, 80)}\"',
        'type: "hermes-session"',
        'domain: "ai"',
        'category: "记忆系统"',
        'provenance:',
        '  workflow: "session_archive_v2"',
        f'  source: "{source_display}"',
        f'  session_id: "{session.session_id}"',
        f'  generated_at: "{batch_ts}"',
        f'created: "{date_str}"',
        f'updated: "{date_str}"',
        'status: "raw"',
        'confidence: "medium"',
        'generated_by: "session_archive_v2.py"',
        'tags:',
        '  - ai',
        '  - session-archive',
        '  - operations',
        '  - memory',
        "---",
        "",
        f"## {safe_text(session.title or 'Session', 100)} ({source_display})",
        "",
        "### 元数据",
        f"- **Session ID**: `{session.session_id}`",
        f"- **来源**: {source_display}",
        f"- **开始**: {started}",
        f"- **结束**: {ended}",
        f"- **时长**: {duration_m:.0f} 分钟",
        f"- **消息数**: {session.message_count}",
        f"- **输入 tokens**: {session.input_tokens}",
        f"- **输出 tokens**: {session.output_tokens}",
        f"- **结束原因**: {session.end_reason or 'N/A'}",
        "",
        "### 用户消息",
        session.first_user_msg or "（无用户消息记录）",
        "",
        "### 助理摘要",
        session.assistant_summary or "（无助理消息记录）",
        "",
    ]
    return "\n".join(lines)


def slug_for(session: SessionInfo) -> str:
    """Generate a gbrain-compatible slug for the session page."""
    date_str = ts_to_date(session.ended_at)
    slug_safe_id = session.session_id.replace("-", "_").replace(".", "_")[:40]
    return f"{date_str}/{slug_safe_id}"


def write_page(content: str, session: SessionInfo) -> str:
    """Write a hermes-session markdown page to macraw and return its file path."""
    date_str = ts_to_date(session.ended_at)
    slug_safe = session.session_id[:40].replace("-", "_").replace(".", "_")
    page_dir = RAW_DIR / date_str
    page_dir.mkdir(parents=True, exist_ok=True)
    page_path = page_dir / f"{ts_to_date(session.ended_at).replace('-','')}_{slug_safe}.md"
    if page_path.exists():
        # Append batch suffix
        page_path = page_dir / f"{ts_to_date(session.ended_at).replace('-','')}_{slug_safe}_{int(time.time())}.md"
    page_path.write_text(content, encoding="utf-8")
    return str(page_path)


def main() -> None:
    args = parse_args()
    db_path = Path(args.db)

    sessions = query_sessions(db_path, args.older_than, args.limit)
    total = len(sessions)
    if total == 0:
        print(f"[OK] No candidates older than {args.older_than} days to archive.")
        return

    print(f"[INFO] Found {total} sessions to archive (older than {args.older_than} days)")
    print(f"[INFO] Already archived: {len(load_ledger())} sessions in ledger")

    batch_ts = datetime.now(timezone.utc).isoformat()
    written = 0

    for session in sessions:
        content = render_page(session, batch_ts)
        if args.dry_run:
            print(f"  [DRY-RUN] Would archive: {session.session_id} | {session.title or '(no title)'} | {session.source} | msgs={session.message_count}")
            continue
        path = write_page(content, session)
        write_ledger(session.session_id)
        written += 1
        print(f"  [OK] {session.session_id[:16]}... → {path}")

    if not args.dry_run:
        print(f"[DONE] Archived {written}/{total} sessions to {RAW_DIR}")
    else:
        print(f"[DRY-RUN] Would archive {total} sessions")


if __name__ == "__main__":
    main()
