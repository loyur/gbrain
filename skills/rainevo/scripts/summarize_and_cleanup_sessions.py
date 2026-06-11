#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
summarize_and_cleanup_sessions.py — Summarize completed subagent sessions and clean up transcripts.

Scans xiangyu/baiqi sessions for status=done, generates LLM summaries,
writes to memory/sessions/<agent>/<session_id>.md, then archives the .jsonl.

Idempotent: skips sessions that already have summaries.

CLI:
  python3 skills/rainevo/scripts/summarize_and_cleanup_sessions.py [--dry-run] [--force] [--agent xiangyu|baiqi|all] [--max-sessions N]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ── .env loading ───────────────────────────────────────────────────────────────

def _load_env() -> None:
    """Load .env from skills/SupremeFormless/.env and workspace root."""
    candidates = [
        Path(__file__).resolve().parent.parent.parent.parent / "skills" / "SupremeFormless" / ".env",
        Path(__file__).resolve().parent.parent.parent.parent / ".env",
    ]
    for env_path in candidates:
        if not env_path.exists():
            continue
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


# ── Paths ──────────────────────────────────────────────────────────────────────

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent.parent
MEMORY_DIR = WORKSPACE_ROOT / "memory"
SESSIONS_SUMMARY_DIR = MEMORY_DIR / "sessions"
CLEANUP_STATE_FILE = MEMORY_DIR / ".session_cleanup_state.json"

AGENT_SESSIONS: Dict[str, Path] = {
    "xiangyu": Path(os.path.expanduser("~/.hermes/agents/xiangyu/sessions")),
    "baiqi": Path(os.path.expanduser("~/.hermes/agents/baiqi/sessions")),
}

# How many characters of transcript to feed to LLM for summarization
MAX_TRANSCRIPT_CHARS = 8000
TRANSCRIPT_EGRESS_ENV = "RAINEVO_ALLOW_TRANSCRIPT_EGRESS"


# ── LLM Call (OpenAI-compatible API) ─────────────────────────────────────────

def _call_llm(prompt: str, system_prompt: str = "", max_tokens: int = 2048) -> str:
    """Call the rainevo unified LLM module for session summarization."""
    from skills.rainevo.core.llm_config import call_llm_str

    return call_llm_str(
        prompt,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        temperature=0.3,
        timeout=120,
    )


def _is_truthy_env(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _check_transcript_egress_authorized(force: bool = False) -> Tuple[bool, str]:
    """Return whether transcript text may be sent to an external LLM."""
    if force:
        return True, "authorized via --force"

    env_value = os.environ.get(TRANSCRIPT_EGRESS_ENV, "")
    if _is_truthy_env(env_value):
        return True, f"authorized via {TRANSCRIPT_EGRESS_ENV}"

    return (
        False,
        f"transcript egress blocked by default; rerun with --force or set {TRANSCRIPT_EGRESS_ENV}=1",
    )


# ── Transcript Extraction ─────────────────────────────────────────────────────

def _extract_transcript_text(jsonl_path: Path, max_chars: int = MAX_TRANSCRIPT_CHARS) -> str:
    """Extract a condensed text representation from a .jsonl transcript.

    Strategy:
    - Extract the subagent task (first user message or session spawn context)
    - Extract assistant text responses (key conclusions)
    - Keep within max_chars budget
    """
    if not jsonl_path.exists():
        return ""

    messages: List[Dict[str, Any]] = []
    try:
        with jsonl_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if obj.get("type") == "message":
                        msg = obj.get("message", {})
                        messages.append(msg)
                except json.JSONDecodeError:
                    continue
    except Exception as e:
        print(f"[WARN] Failed to read transcript {jsonl_path}: {e}", file=sys.stderr)
        return ""

    if not messages:
        return ""

    # Build condensed text
    parts: List[str] = []

    # 1. First assistant message (usually the task acknowledgment)
    # 2. Last 3 assistant text messages (usually conclusions/summary)
    assistant_msgs = [
        m for m in messages
        if m.get("role") == "assistant" and m.get("content")
    ]

    # Extract task from first user message (the subagent task)
    user_msgs = [
        m for m in messages
        if m.get("role") == "user" and m.get("content")
    ]

    # Get task from first user message
    if user_msgs:
        task_text = _extract_text_from_content(user_msgs[0].get("content", ""))
        if task_text:
            parts.append(f"[TASK]\n{task_text[:2000]}")

    # Get key assistant messages
    if assistant_msgs:
        # First assistant message (approach/plan)
        first_text = _extract_text_from_content(assistant_msgs[0].get("content", ""))
        if first_text:
            parts.append(f"[APPROACH]\n{first_text[:2000]}")

        # Last few assistant messages (conclusions)
        for msg in assistant_msgs[-3:]:
            text = _extract_text_from_content(msg.get("content", ""))
            if text:
                parts.append(f"[CONCLUSION]\n{text[:2000]}")

    combined = "\n\n---\n\n".join(parts)

    # Trim to max_chars
    if len(combined) > max_chars:
        # Keep first and last parts
        half = max_chars // 2
        combined = combined[:half] + "\n\n...[truncated]...\n\n" + combined[-half:]

    return combined


def _extract_text_from_content(content: Any) -> str:
    """Extract plain text from message content (handles both string and list formats)."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        texts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    texts.append(block.get("text", ""))
            elif isinstance(block, str):
                texts.append(block)
        return "\n".join(texts).strip()
    return ""


# ── Session Discovery ─────────────────────────────────────────────────────────

def _load_cleanup_state() -> Dict[str, Any]:
    """Load previously cleaned-up session IDs."""
    if CLEANUP_STATE_FILE.exists():
        try:
            return json.loads(CLEANUP_STATE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"cleaned": []}


def _save_cleanup_state(state: Dict[str, Any]) -> None:
    """Persist cleanup state."""
    CLEANUP_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CLEANUP_STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _get_done_sessions(agent_name: str) -> List[Dict[str, Any]]:
    """Get sessions with status=done for a given agent."""
    sessions_dir = AGENT_SESSIONS.get(agent_name)
    if not sessions_dir or not sessions_dir.exists():
        return []

    sessions_json = sessions_dir / "sessions.json"
    if not sessions_json.exists():
        return []

    try:
        data = json.loads(sessions_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []

    done_sessions = []
    for session_key, session_meta in data.items():
        if session_meta.get("status") != "done":
            continue
        session_id = session_meta.get("sessionId", "")
        if not session_id:
            continue
        session_file = session_meta.get("sessionFile", "")
        started_at = session_meta.get("startedAt")
        ended_at = session_meta.get("endedAt")
        spawned_by = session_meta.get("spawnedBy", "")
        runtime_ms = session_meta.get("runtimeMs", 0)

        done_sessions.append({
            "session_id": session_id,
            "session_key": session_key,
            "session_file": session_file,
            "started_at": started_at,
            "ended_at": ended_at,
            "spawned_by": spawned_by,
            "runtime_ms": runtime_ms,
            "agent": agent_name,
        })

    # Sort by endedAt descending (newest first)
    done_sessions.sort(key=lambda s: s.get("ended_at", 0) or 0, reverse=True)
    return done_sessions


# ── Summary Generation ────────────────────────────────────────────────────────

SUMMARY_SYSTEM_PROMPT = """你是一个会话摘要助手。你的任务是从 subagent 会话记录中提取结构化摘要。
输出格式必须是纯 Markdown，严格按以下模板：

# Session Summary: {{session_id}}

**Agent**: {{agent}}
**Task**: <一句话描述任务目标>
**Verdict/结论**: <pass/fail/其他结论>
**关键证据**: <证据摘要，2-3句话>
**遗留问题**: <如有，否则写"无">
**运行时间**: {{started}} ~ {{ended}}（{{duration}}）

## 摘要
<3-5句话概括会话的核心过程与结果>

请用中文输出。不要输出模板占位符之外的多余内容。"""


def _generate_summary(session_info: Dict[str, Any], transcript_text: str) -> str:
    """Generate a summary for a session using LLM."""
    session_id = session_info["session_id"]
    agent = session_info["agent"]
    started = _format_ts(session_info.get("started_at"))
    ended = _format_ts(session_info.get("ended_at"))
    duration = _format_duration(session_info.get("runtime_ms", 0))

    user_prompt = f"""请为以下 subagent 会话生成摘要。

会话 ID: {session_id}
Agent: {agent}
开始时间: {started}
结束时间: {ended}
运行时长: {duration}

## 会话记录（节选）

{transcript_text}

请严格按照系统提示中的模板格式输出摘要。"""

    result = _call_llm(
        prompt=user_prompt,
        system_prompt=SUMMARY_SYSTEM_PROMPT,
        max_tokens=1024,
    )

    if not result:
        # Fallback: generate a basic summary without LLM
        result = f"""# Session Summary: {session_id}

**Agent**: {agent}
**Task**: <LLM 摘要生成失败，需手动补充>
**Verdict/结论**: unknown
**关键证据**: <未能提取>
**遗留问题**: 无
**运行时间**: {started} ~ {ended}（{duration}）

## 摘要
LLM 调用失败，无法自动生成摘要。"""

    return result


# ── Formatting Helpers ────────────────────────────────────────────────────────

def _format_ts(ts_ms: Optional[int]) -> str:
    """Format millisecond timestamp to readable string."""
    if not ts_ms:
        return "unknown"
    try:
        dt = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return "unknown"


def _format_duration(ms: int) -> str:
    """Format milliseconds to human-readable duration."""
    if not ms:
        return "unknown"
    seconds = ms // 1000
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    remaining = seconds % 60
    if minutes < 60:
        return f"{minutes}m {remaining}s"
    hours = minutes // 60
    remaining_min = minutes % 60
    return f"{hours}h {remaining_min}m"


# ── Core Logic ────────────────────────────────────────────────────────────────

def process_session(
    session_info: Dict[str, Any],
    dry_run: bool = False,
    force: bool = False,
) -> bool:
    """Process a single session: summarize and cleanup.

    Returns True if the session was processed (or would be in dry-run).
    """
    session_id = session_info["session_id"]
    agent = session_info["agent"]
    session_file = session_info["session_file"]

    # Output directory for summary
    agent_summary_dir = SESSIONS_SUMMARY_DIR / agent
    summary_path = agent_summary_dir / f"{session_id}.md"

    # Check idempotency: skip if summary already exists
    if summary_path.exists():
        print(f"  [SKIP] Summary exists: {summary_path.name}")
        return False

    # Check if transcript file exists
    jsonl_path = Path(session_file)
    if not jsonl_path.exists():
        print(f"  [WARN] Transcript missing: {session_file}")
        return False

    # Extract transcript text
    print(f"  [EXTRACT] Reading transcript: {session_id[:8]}...")
    transcript_text = _extract_transcript_text(jsonl_path)

    if not transcript_text:
        print(f"  [WARN] Empty transcript for {session_id}")
        return False

    if dry_run:
        print(f"  [DRY-RUN] Would summarize {session_id} -> {summary_path}")
        print("  [DRY-RUN] Transcript egress remains disabled; no external API call will be made")
        return True

    allowed, reason = _check_transcript_egress_authorized(force=force)
    if not allowed:
        print(f"  [REFUSE] {reason}")
        return False

    # Generate summary via LLM
    print(f"  [LLM] Generating summary for {session_id[:8]}... ({reason})")
    summary = _generate_summary(session_info, transcript_text)

    # Write summary
    agent_summary_dir.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(summary, encoding="utf-8")
    print(f"  [WRITE] Summary saved: {summary_path}")

    # Archive the transcript (move to archive/ instead of deleting)
    archive_dir = Path(session_file).parent / "archive" / "summarized"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archived_path = archive_dir / f"{jsonl_path.name}.archived_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    try:
        shutil.move(str(jsonl_path), str(archived_path))
        print(f"  [ARCHIVE] Transcript archived: {archived_path.name}")
    except Exception as e:
        print(f"  [WARN] Failed to archive {session_file}: {e}", file=sys.stderr)
        # Don't fail - summary was still written

    return True


def main():
    parser = argparse.ArgumentParser(
        description="Summarize completed subagent sessions and archive transcripts"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview transcript extraction and targets without writing or sending anything externally",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help=f"Allow transcript text to be sent externally for summarization; default is blocked unless {TRANSCRIPT_EGRESS_ENV}=1",
    )
    parser.add_argument(
        "--agent",
        choices=["xiangyu", "baiqi", "all"],
        default="all",
        help="Which agent's sessions to process (default: all)",
    )
    parser.add_argument(
        "--max-sessions",
        type=int,
        default=10,
        help="Maximum sessions to process per run (default: 10)",
    )
    args = parser.parse_args()

    print(f"=== Session Summary & Cleanup ===")
    print(f"  dry_run={args.dry_run}, force={args.force}, agent={args.agent}, max={args.max_sessions}")
    allowed, reason = _check_transcript_egress_authorized(force=args.force)
    print(f"  transcript_egress={'enabled' if allowed and not args.dry_run else 'disabled'} ({reason if not args.dry_run else 'dry-run mode'})")
    print()

    if not args.dry_run and not allowed:
        print(f"[REFUSE] {reason}", file=sys.stderr)
        sys.exit(2)

    # Load cleanup state for idempotency tracking
    state = _load_cleanup_state()
    cleaned_set = set(state.get("cleaned", []))

    agents = ["xiangyu", "baiqi"] if args.agent == "all" else [args.agent]
    total_processed = 0
    total_skipped = 0

    for agent_name in agents:
        print(f"--- Agent: {agent_name} ---")

        sessions = _get_done_sessions(agent_name)
        if not sessions:
            print("  No done sessions found.")
            continue

        print(f"  Found {len(sessions)} done sessions")

        agent_processed = 0
        for session_info in sessions:
            if agent_processed >= args.max_sessions:
                print(f"  [LIMIT] Reached max sessions ({args.max_sessions})")
                break

            session_id = session_info["session_id"]

            # Check if already cleaned
            if session_id in cleaned_set:
                total_skipped += 1
                continue

            # Also check if summary file exists (belt-and-suspenders)
            summary_path = SESSIONS_SUMMARY_DIR / agent_name / f"{session_id}.md"
            if summary_path.exists():
                cleaned_set.add(session_id)
                total_skipped += 1
                continue

            processed = process_session(session_info, dry_run=args.dry_run, force=args.force)
            if processed:
                cleaned_set.add(session_id)
                total_processed += 1
                agent_processed += 1

        print()

    # Save cleanup state
    if not args.dry_run:
        state["cleaned"] = sorted(cleaned_set)
        _save_cleanup_state(state)

    print(f"=== Summary ===")
    print(f"  Processed: {total_processed}")
    print(f"  Skipped (already done): {total_skipped}")
    print(f"  Cleanup state: {len(cleaned_set)} total tracked")


if __name__ == "__main__":
    main()
