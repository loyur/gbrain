#!/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python
"""
dialog_sediment.py — Daily dialog sediment extraction from Hermes sessions.

Scans today's completed sessions from state.db, uses LLM (glm-5-turbo) to
extract valuable conclusions (decisions, corrections, preference changes,
lessons learned, risk warnings), and writes a consolidated daily markdown
file to macraw/ai/经验沉淀/对话沉淀/.

Usage:
  python3 scripts/cron/dialog_sediment.py [--dry-run]
  python3 scripts/cron/dialog_sediment.py [--db /path/to/state.db] [--dry-run]

Exit code: always 0 (cron uses stdout content for failure detection).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

# ── Paths ──────────────────────────────────────────────────────────────────

WORKSPACE = Path.home() / ".hermes"
STATE_DB = WORKSPACE / "state.db"
OUTPUT_DIR = (
    WORKSPACE
    / "skills/rainevo/memory/macraw/ai/经验沉淀/对话沉淀"
)
CST = timezone(timedelta(hours=8))

# ── LLM call ───────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """你是一个 Hermes 对话沉淀分析助手。你的任务是阅读 Hermes 对话 session 内容，
提取有沉淀价值的结论性内容。

提取维度（每 session）：
1. **决策** (Decision)：选了什么方案、否了什么方案、架构/工具/流程的取舍
2. **纠正** (Correction)：用户修正了之前的认知、规则、偏好
3. **偏好变更** (Preference Change)：新的工作方式偏好、工具偏好
4. **经验教训** (Lesson)：pitfall、踩坑、成功模式、技术洞察
5. **风险预警** (Risk)：需要后续注意的风险、容易被遗忘的约束

提取原则：
- 只提取**有沉淀价值的**结论性内容，跳过纯问答/闲聊/状态查询
- 保留用户的原话关键句（引用形式）
- 标注来源 session_id 和会话主题
- 如果当前 session 完全没有沉淀价值，输出 {"decision": "无"} 表示跳过

输出必须是 JSON 格式，结构如下：
{
  "session_id": "...",
  "session_title": "...",
  "timestamp": "...",
  "has_conclusions": true/false,
  "decisions": [{"conclusion": "...", "quote": "..."}],
  "corrections": [{"conclusion": "...", "quote": "..."}],
  "preference_changes": [{"conclusion": "...", "quote": "..."}],
  "lessons": [{"conclusion": "...", "quote": "..."}],
  "risks": [{"conclusion": "...", "quote": "..."}]
}

如果 has_conclusions 为 false，则 dimensions 数组都为空。"""

ANALYSIS_PROMPT_TEMPLATE = """分析以下 Hermes 对话 session，提取有沉淀价值的结论。

Session ID: {session_id}
Session 标题: {session_title}
来源: {source}
开始时间: {started_at}
结束时间: {ended_at}
消息数: {message_count}
输入 tokens: {input_tokens}
输出 tokens: {output_tokens}

--- 对话内容 ---
{transcript}
--- 对话结束 ---

请按系统提示的 JSON 格式输出分析结果。"""


def _load_env() -> None:
    """Load .env from Hermes home."""
    env_path = WORKSPACE / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env()


def _call_llm(prompt: str, system_prompt: str = "", max_tokens: int = 4096) -> str:
    """Call LLM using rainevo unified config (glm-5-turbo chain)."""
    from skills.rainevo.core.llm_config import call_llm_str

    return call_llm_str(
        prompt,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        temperature=0.2,
        timeout=120,
    )


# ── DB query ────────────────────────────────────────────────────────────────


def _timestamp_from_datetime(dt: datetime) -> float:
    """Convert a datetime to Unix timestamp."""
    return dt.timestamp()


@dataclass
class SessionInfo:
    session_id: str
    source: str
    title: str
    started_at: float
    ended_at: Optional[float]
    message_count: int
    input_tokens: int
    output_tokens: int
    end_reason: Optional[str]


def query_today_sessions(db_path: Path) -> List[SessionInfo]:
    """Query sessions that completed today (CST 00:00 to now)."""
    if not db_path.exists():
        print(f"[ERROR] DB not found: {db_path}", file=sys.stderr)
        sys.exit(1)

    now = datetime.now(CST)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_ts = today_start.timestamp()
    now_ts = now.timestamp()

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    rows = cur.execute(
        """
        SELECT id, source, title, started_at, ended_at, message_count,
               input_tokens, output_tokens, end_reason
        FROM sessions
        WHERE ended_at IS NOT NULL
          AND archived = 0
          AND ended_at >= ?
          AND ended_at <= ?
          AND (handoff_state IS NULL OR handoff_state NOT IN ('pending', 'active'))
        ORDER BY ended_at ASC
        """,
        (today_start_ts, now_ts),
    ).fetchall()

    results: list[SessionInfo] = []
    for row in rows:
        sid = row["id"] or ""
        results.append(
            SessionInfo(
                session_id=sid,
                source=row["source"] or "",
                title=row["title"] or "",
                started_at=row["started_at"] or 0,
                ended_at=row["ended_at"] or 0,
                message_count=row["message_count"] or 0,
                input_tokens=row["input_tokens"] or 0,
                output_tokens=row["output_tokens"] or 0,
                end_reason=row["end_reason"] or "",
            )
        )

    conn.close()
    return results


def get_session_messages(db_path: Path, session_id: str, max_chars: int = 12000) -> str:
    """Retrieve session messages as a condensed transcript."""
    if not db_path.exists():
        return ""

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    rows = cur.execute(
        """
        SELECT role, content, timestamp
        FROM messages
        WHERE session_id = ? AND active = 1
        ORDER BY timestamp ASC
        """,
        (session_id,),
    ).fetchall()

    conn.close()

    parts: list[str] = []
    char_count = 0
    truncation_note = ""

    for msg in rows:
        role = msg["role"] or ""
        content = (msg["content"] or "").strip()
        if not content:
            continue

        # Truncate tool output heavily
        if role == "tool":
            content = content[:300] + ("...(truncated)" if len(content) > 300 else "")
        elif role == "user":
            # Keep first 2000 chars of user messages
            content = content[:2000] + ("...(truncated)" if len(content) > 2000 else "")

        entry = f"[{role}] {content}\n"
        entry_len = len(entry)
        if char_count + entry_len > max_chars:
            truncation_note = f"\n... (transcript truncated at {max_chars} chars)"
            break
        parts.append(entry)
        char_count += entry_len

    transcript = "".join(parts) + truncation_note
    # Sanitize for JSON embedding
    transcript = transcript.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return transcript


# ── LLM Analysis ────────────────────────────────────────────────────────────


def _clean_llm_response(text: str) -> str:
    """Clean up LLM response — strip markdown fences, extract JSON block."""
    text = text.strip()
    # Remove markdown code fences
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _extract_timestamp(ts: float) -> str:
    """Format Unix timestamp as CST datetime string."""
    if ts == 0:
        return "unknown"
    return datetime.fromtimestamp(ts, tz=CST).strftime("%Y-%m-%d %H:%M:%S")


def analyze_session(session: SessionInfo, transcript: str) -> Dict[str, Any]:
    """Send session transcript to LLM for conclusion extraction."""
    prompt = ANALYSIS_PROMPT_TEMPLATE.format(
        session_id=session.session_id,
        session_title=session.title or "(无标题)",
        source=session.source or "unknown",
        started_at=_extract_timestamp(session.started_at),
        ended_at=_extract_timestamp(session.ended_at),
        message_count=session.message_count,
        input_tokens=session.input_tokens,
        output_tokens=session.output_tokens,
        transcript=transcript,
    )

    try:
        response = _call_llm(prompt, system_prompt=SYSTEM_PROMPT, max_tokens=4096)
    except Exception as e:
        print(f"[WARN] LLM call failed for {session.session_id[:16]}...: {e}", file=sys.stderr)
        return {"has_conclusions": False, "error": str(e)}

    cleaned = _clean_llm_response(response)
    try:
        result = json.loads(cleaned)
        if not isinstance(result, dict):
            raise ValueError("Response is not a dict")
        return result
    except (json.JSONDecodeError, ValueError) as e:
        print(
            f"[WARN] Failed to parse LLM response for {session.session_id[:16]}...: {e}",
            file=sys.stderr,
        )
        return {"has_conclusions": False, "error": f"JSON parse error: {e}", "raw": cleaned[:500]}


# ── Output ──────────────────────────────────────────────────────────────────


def _slugify(text: str, max_len: int = 40) -> str:
    """Make a URL-safe slug from text."""
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[-\s]+", "-", text).strip("-")
    return text[:max_len]


def _safe_title(text: str, max_len: int = 80) -> str:
    """Truncate and sanitize for frontmatter title."""
    text = text.replace('"', "'").replace("\n", " ")
    if len(text) > max_len:
        text = text[: max_len - 3] + "..."
    return text


def _dimension_label(key: str) -> str:
    labels = {
        "decisions": "决策",
        "corrections": "纠正",
        "preference_changes": "偏好变更",
        "lessons": "经验教训",
        "risks": "风险预警",
    }
    return labels.get(key, key)


def render_daily_file(
    date_str: str,
    analyses: list[Dict[str, Any]],
    total_sessions: int,
) -> str | None:
    """Render consolidated daily markdown file. Returns content string or None if no conclusions."""
    # Filter to sessions with conclusions
    valuable = [a for a in analyses if a.get("has_conclusions") and a.get("error") is None]
    if not valuable:
        return None

    lines: list[str] = [
        "---",
        f'title: "对话沉淀 {date_str}"',
        "domain: ai",
        f'date: "{date_str}"',
        "type: conclusion",
        "sources: [\"dialog_sediment\", \"hermes_session\"]",
        "tags:",
        "  - ai",
        "  - dialog-sediment",
        "  - daily",
        f"sessions_analyzed: {total_sessions}",
        f"sessions_with_conclusions: {len(valuable)}",
        "---",
        "",
        f"# 对话沉淀 {date_str}",
        "",
        f"分析 {total_sessions} 个 session，其中 {len(valuable)} 个有沉淀价值的结论。",
        "",
    ]

    for idx, analysis in enumerate(valuable, 1):
        session_id = analysis.get("session_id", "unknown")
        session_title = analysis.get("session_title", "") or ""
        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append(
            f"## {idx}. {_safe_title(session_title, 80) if session_title else f'Session {session_id[:12]}...'}"
        )
        lines.append("")
        lines.append(f"- **Session ID**: `{session_id}`")
        if session_title:
            lines.append(f"- **主题**: {session_title}")
        lines.append("")

        for dim_key in ["decisions", "corrections", "preference_changes", "lessons", "risks"]:
            items = analysis.get(dim_key, [])
            if not items:
                continue
            dim_label = _dimension_label(dim_key)
            lines.append(f"### {dim_label}")
            lines.append("")
            for item in items:
                conclusion = item.get("conclusion", "")
                quote = item.get("quote", "")
                if conclusion:
                    lines.append(f"- **{conclusion}**")
                if quote:
                    # Quote is already in Chinese, use smart quotation
                    lines.append(f"  - > {_safe_title(quote, 200)}")
            lines.append("")

    return "\n".join(lines)


# ── Main ─────────────────────────────────────────────────────────────────────


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Extract dialog conclusions from today's Hermes sessions."
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print extraction results to stdout without writing files",
    )
    p.add_argument(
        "--db",
        type=str,
        default=str(STATE_DB),
        help=f"SQLite db path (default: {STATE_DB})",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()
    db_path = Path(args.db)
    date_str = datetime.now(CST).strftime("%Y-%m-%d")

    # Ensure skill import path
    hermes_home = str(WORKSPACE)
    if hermes_home not in sys.path:
        sys.path.insert(0, hermes_home)

    # Query today's sessions
    sessions = query_today_sessions(db_path)
    total = len(sessions)

    if total == 0:
        if args.dry_run:
            print(f"[DRY-RUN] 今日（{date_str}）无已完成 session")
        return

    print(f"[INFO] 今日（{date_str}）发现 {total} 个已完成 session", file=sys.stderr if not args.dry_run else sys.stdout)

    # Analyze each session
    analyses: list[Dict[str, Any]] = []
    for session in sessions:
        session_id_short = session.session_id[:16]
        title = session.title or "(无标题)"
        print(
            f"  [分析] {session_id_short}... — {title}",
            file=sys.stderr if not args.dry_run else sys.stdout,
        )

        transcript = get_session_messages(db_path, session.session_id)
        if not transcript:
            print(f"  [跳过] {session_id_short}... — 无对话内容", file=sys.stderr if not args.dry_run else sys.stdout)
            continue

        analysis = analyze_session(session, transcript)
        analysis["session_id"] = session.session_id
        analysis["session_title"] = session.title
        if "error" in analysis:
            print(
                f"  [WARN] {session_id_short}... analysis error: {analysis['error']}",
                file=sys.stderr if not args.dry_run else sys.stdout,
            )

        analyses.append(analysis)

    if args.dry_run:
        # Print detailed results
        print(f"\n=== DRY-RUN: 对话沉淀分析结果 — {date_str} ===")
        print(f"共分析 {total} 个 session")

        valuable = [a for a in analyses if a.get("has_conclusions") and a.get("error") is None]
        skipped = total - len(valuable)
        if skipped > 0:
            print(f"跳过 {skipped} 个无沉淀价值的 session")

        for a in valuable:
            sid = a.get("session_id", "unknown")[:16]
            title = a.get("session_title", "(无标题)")
            print(f"\n  ○ {sid}... — {title}")
            for dim_key in ["decisions", "corrections", "preference_changes", "lessons", "risks"]:
                items = a.get(dim_key, [])
                if items:
                    label = _dimension_label(dim_key)
                    print(f"    [{label}]")
                    for item in items:
                        conclusion = item.get("conclusion", "")
                        print(f"      - {_safe_title(conclusion, 120)}")

        print(f"\n[DRY-RUN] 文件未写入。共 {len(valuable)} 个 session 有沉淀价值。")
        return

    # Render daily file
    content = render_daily_file(date_str, analyses, total)
    if content is None:
        # No valuable conclusions today — silent exit per cron policy
        return

    # Ensure output directory exists
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Write file
    output_path = OUTPUT_DIR / f"{date_str}.md"
    output_path.write_text(content, encoding="utf-8")
    print(
        f"[OK] 对话沉淀写入: {output_path}",
        file=sys.stderr,  # stderr so it doesn't pollute cron stdout
    )


if __name__ == "__main__":
    main()
