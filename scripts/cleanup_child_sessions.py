#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
childSessions 自动清理脚本
- 扫描各 agent 的 sessions.json，找出 status=done 的 child sessions
- 按父会话分组计数，超过阈值时批量调用 LLM 生成摘要
- 摘要写入 memory/sessions/child-summaries/cleanup_YYYYMMDD_HHmmss.md
- transcript 移入 .trash/ 目录（软删除）
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ── Ensure Hermes home is on sys.path before skills imports ──────────────────
HERMES_HOME = Path("/Users/loyuruan/.hermes")
if str(HERMES_HOME) not in sys.path:
    sys.path.insert(0, str(HERMES_HOME))

from skills.rainevo.llm_config import call_llm

# ── Paths ──────────────────────────────────────────────────────────────────────

HERMES_DIR = Path.home() / ".hermes"
AGENTS_DIR = HERMES_DIR / "agents"
TRASH_DIR = HERMES_DIR / ".trash" / "sessions"
SUMMARIES_DIR = HERMES_DIR / "memory" / "sessions" / "child-summaries"

CST = timezone(timedelta(hours=8))

AGENT_NAMES = ["main", "baiqi", "xiangyu", "zhangliang", "codex"]

# ── Logging ────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("cleanup")



# ── Transcript Reading ────────────────────────────────────────────────────────

def read_transcript_head(transcript_path: Path, max_chars: int = 6000) -> str:
    """Read first N chars from a JSONL transcript, extracting user/assistant messages."""
    if not transcript_path.exists():
        return "(transcript file not found)"

    lines = []
    total = 0
    with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if total >= max_chars:
                break
            lines.append(line.rstrip())
            total += len(line)

    # Extract user and assistant messages
    messages = []
    for line in lines:
        try:
            obj = json.loads(line)
            if obj.get("type") == "message":
                msg = obj.get("message", {})
                role = msg.get("role", "")
                content = msg.get("content", "")
                if isinstance(content, list):
                    parts = []
                    for item in content:
                        if isinstance(item, dict) and item.get("type") == "text":
                            parts.append(item.get("text", "")[:300])
                    content = " ".join(parts)
                if role in ("user", "assistant") and content:
                    # Truncate long messages
                    content = str(content)[:500]
                    messages.append(f"[{role}]: {content}")
        except (json.JSONDecodeError, KeyError):
            pass

    return "\n".join(messages[-30:]) if messages else "(no user/assistant messages found)"


def read_transcript_artifacts(transcript_path: Path) -> List[str]:
    """Scan transcript for file/tool references to extract artifact paths."""
    if not transcript_path.exists():
        return []

    artifacts = set()
    with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                obj = json.loads(line)
                if obj.get("type") == "message":
                    msg = obj.get("message", {})
                    content = msg.get("content", "")
                    if isinstance(content, list):
                        for item in content:
                            if isinstance(item, dict):
                                text = item.get("text", "")
                                if text:
                                    # Look for file paths
                                    for m in re.finditer(r'(?:path|file|output)["\s:=]+(["\']?)([\w/.~\-]+\.\w+)\1', text):
                                        artifacts.add(m.group(2))
                    elif isinstance(content, str):
                        for m in re.finditer(r'(?:path|file|output)["\s:=]+(["\']?)([\w/.~\-]+\.\w+)\1', content):
                            artifacts.add(m.group(2))
            except (json.JSONDecodeError, KeyError):
                pass

    return sorted(artifacts)[:10]


# ── Session Discovery ─────────────────────────────────────────────────────────

def discover_sessions(
    parent_session_filter: Optional[str] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Discover all child sessions grouped by parent key.

    Returns: {parent_key: [child_session_info, ...]}
    """
    result: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for agent_name in AGENT_NAMES:
        sessions_json = AGENTS_DIR / agent_name / "sessions" / "sessions.json"
        if not sessions_json.exists():
            continue

        try:
            data = json.loads(sessions_json.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            log.warning("Failed to read %s: %s", sessions_json, e)
            continue

        for key, meta in data.items():
            # Support both :run: (cron sub-sessions) and :subagent: (feishu sub-sessions)
            if ":run:" not in key and ":subagent:" not in key:
                continue

            # Extract parent key
            if ":run:" in key:
                parent_key = key.split(":run:")[0]
            else:  # ":subagent:" in key
                parent_key = key.split(":subagent:")[0]

            # Apply parent filter if specified
            if parent_session_filter and parent_session_filter not in parent_key:
                continue

            status = meta.get("status", "")
            session_id = meta.get("sessionId", "")
            started_at = meta.get("startedAt")
            ended_at = meta.get("endedAt")
            label = meta.get("label", "")

            # Convert timestamps
            def ts_to_str(ts):
                if ts:
                    try:
                        return datetime.fromtimestamp(ts / 1000, tz=CST).isoformat()
                    except (TypeError, OSError, ValueError):
                        return str(ts)
                return ""

            result[parent_key].append({
                "child_key": key,
                "session_id": session_id,
                "status": status,
                "label": label,
                "started_at": ts_to_str(started_at),
                "ended_at": ts_to_str(ended_at),
                "transcript_path": AGENTS_DIR / agent_name / "sessions" / f"{session_id}.jsonl",
                "agent_name": agent_name,
            })

    return dict(result)


# ── LLM Summarization ─────────────────────────────────────────────────────────

SYSTEM_PROMPT = """你是一个会话摘要助手。你的任务是阅读多个子会话的对话记录，为每个会话生成简洁的摘要。

对每个会话，请生成以下字段（用中文）：
- task_summary: 1-2句话概括任务内容
- key_result: 关键产出（如有）
- artifacts: 涉及的文件/资源路径（如有，用逗号分隔）
- followups: 遗留事项（如有）

请严格按照以下 JSON 格式输出，不要添加任何其他文字：
```json
[
  {
    "session_id": "xxx",
    "task_summary": "...",
    "key_result": "...",
    "artifacts": "...",
    "followups": "..."
  }
]
```"""


class SummarizationError(Exception):
    """Raised when LLM summarization fails."""

    pass


def batch_summarize(sessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Call LLM to generate summaries for a batch of sessions.

    Returns list of summary dicts on success.
    Raises SummarizationError on failure (LLM call failed or parse error).
    """
    if not sessions:
        return []

    # Build prompt with transcript excerpts
    session_blocks = []
    for s in sessions:
        sid = s["session_id"][:8]
        transcript = read_transcript_head(s["transcript_path"])
        artifacts = read_transcript_artifacts(s["transcript_path"])
        child_key = s.get('child_key', '')
        if ':run:' in child_key:
            parent_key = child_key.split(':run:')[0]
        elif ':subagent:' in child_key:
            parent_key = child_key.split(':subagent:')[0]
        else:
            parent_key = s.get('parent_key', '?')
        block = f"### 会话 {s['session_id']} (前8位: {sid})\n"
        block += f"- 父会话: {parent_key}\n"
        block += f"- 标签: {s['label']}\n"
        block += f"- 开始: {s['started_at']}\n"
        block += f"- 结束: {s['ended_at']}\n"
        if artifacts:
            block += f"- 涉及文件: {', '.join(artifacts)}\n"
        block += f"\n对话记录:\n{transcript}\n"
        session_blocks.append(block)

    prompt = "请为以下会话生成摘要：\n\n" + "\n---\n".join(session_blocks)

    result = call_llm(prompt, system_prompt=SYSTEM_PROMPT, max_tokens=4096, temperature=0.2)

    if not result.get("ok"):
        raise SummarizationError(result.get("error", "LLM call failed"))

    content = result["content"]

    # Parse JSON from response
    try:
        # Extract JSON from markdown code block if present
        json_match = re.search(r"```json\s*\n(.*?)\n\s*```", content, re.DOTALL)
        if json_match:
            content = json_match.group(1)
        elif "```" in content:
            json_match = re.search(r"```\s*\n(.*?)\n\s*```", content, re.DOTALL)
            if json_match:
                content = json_match.group(1)

        summaries = json.loads(content)
        if isinstance(summaries, list):
            return summaries
    except (json.JSONDecodeError, AttributeError) as e:
        raise SummarizationError(f"JSON parse failed: {e}")

    raise SummarizationError("LLM response was not a JSON list")


# ── Summary File Generation ────────────────────────────────────────────────────

def generate_summary_md(
    parent_key: str,
    sessions: List[Dict[str, Any]],
    summaries: List[Dict[str, Any]],
) -> str:
    """Generate markdown summary content."""
    now = datetime.now(CST)
    lines = [
        f"# Child Sessions 清理摘要",
        f"",
        f"- **清理时间**: {now.isoformat()}",
        f"- **父会话**: `{parent_key}`",
        f"- **清理数量**: {len(sessions)}",
        f"",
    ]

    # Build a lookup from summaries
    summary_map = {}
    for sm in summaries:
        sid = sm.get("session_id", "")
        # Match by full ID or prefix
        for s in sessions:
            if s["session_id"] == sid or s["session_id"].startswith(sid):
                summary_map[s["session_id"]] = sm
                break
            if sid and s["session_id"].startswith(sid):
                summary_map[s["session_id"]] = sm
                break

    for s in sessions:
        sid_short = s["session_id"][:8]
        parent_key_short = s.get('parent_key', parent_key)
        parent_sid_short = parent_key_short.split(":")[-1][:8] if ":" in parent_key_short else parent_key_short[:8]
        sm = summary_map.get(s["session_id"], {})

        lines.append(f"## [{s['agent_name']}] {s['label']} ({sid_short})")
        lines.append(f"- **child_session_id**: {s['session_id']}")
        lines.append(f"- **agent_id**: {s['agent_name']}")
        lines.append(f"- **parent_session_id**: {parent_sid_short}")
        lines.append(f"- **status**: done")
        lines.append(f"- **created_at**: {s['started_at']}")
        lines.append(f"- **completed_at**: {s['ended_at']}")
        lines.append(f"- **task_summary**: {sm.get('task_summary', '(摘要生成失败)')}")
        lines.append(f"- **key_result**: {sm.get('key_result', '')}")
        lines.append(f"- **artifacts**: {sm.get('artifacts', '')}")
        lines.append(f"- **followups**: {sm.get('followups', '')}")
        lines.append("")

    return "\n".join(lines)


# ── Cleanup ────────────────────────────────────────────────────────────────────

def move_to_trash(transcript_path: Path) -> bool:
    """Move transcript file to .trash/ directory."""
    if not transcript_path.exists():
        log.warning("Transcript not found, skipping: %s", transcript_path)
        return True  # Not an error — file already gone

    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    dest = TRASH_DIR / transcript_path.name

    # Avoid collision
    if dest.exists():
        stem = transcript_path.stem
        suffix = transcript_path.suffix
        ts = datetime.now(CST).strftime("%Y%m%d_%H%M%S")
        dest = TRASH_DIR / f"{stem}.trashed.{ts}{suffix}"

    try:
        shutil.move(str(transcript_path), str(dest))
        log.info("Moved to trash: %s -> %s", transcript_path.name, dest.name)
        return True
    except OSError as e:
        log.error("Failed to move %s: %s", transcript_path, e)
        return False


# ── Main Logic ────────────────────────────────────────────────────────────────

def run(args: argparse.Namespace) -> int:
    """Main cleanup logic. Returns exit code."""
    threshold = args.threshold
    parent_filter = args.parent_session
    dry_run = args.dry_run

    log.info("Starting child session cleanup (dry_run=%s, threshold=%d)", dry_run, threshold)

    # Discover sessions
    all_parents = discover_sessions(parent_filter)

    if not all_parents:
        log.info("No child sessions found.")
        return 0

    # Filter: only status=done
    cleanup_candidates: Dict[str, List[Dict[str, Any]]] = {}
    report_lines = []

    for parent_key, children in sorted(all_parents.items()):
        done_children = [c for c in children if c["status"] == "done"]
        running_children = [c for c in children if c["status"] == "running"]
        unknown_children = [c for c in children if c["status"] not in ("done", "running")]

        report_lines.append(
            f"  {parent_key}: done={len(done_children)}, running={len(running_children)}, "
            f"no_status={len(unknown_children)}"
        )

        if len(done_children) > threshold:
            cleanup_candidates[parent_key] = done_children

    # Print report
    log.info("Session status report:")
    for line in report_lines:
        log.info(line)

    total_done = sum(
        1
        for children in all_parents.values()
        for c in children
        if c["status"] == "done"
    )
    log.info(
        "Total done children: %d | Parents exceeding threshold (%d): %d",
        total_done,
        threshold,
        len(cleanup_candidates),
    )

    if dry_run:
        log.info("[DRY RUN] No cleanup performed.")
        if cleanup_candidates:
            log.info("[DRY RUN] Would clean up:")
            for pk, children in cleanup_candidates.items():
                log.info("[DRY RUN]   %s: %d sessions", pk, len(children))
        return 0

    if not cleanup_candidates:
        log.info("No parent sessions exceed threshold. Nothing to clean up.")
        return 0

    # Perform cleanup
    SUMMARIES_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(CST).strftime("%Y%m%d_%H%M%S")

    errors = 0

    for parent_key, children in cleanup_candidates.items():
        log.info("Processing parent: %s (%d done sessions)", parent_key, len(children))

        # Batch summarize (up to 10 per LLM call to stay within token limits)
        batch_size = 10
        all_summaries = []
        parent_failed = False

        for i in range(0, len(children), batch_size):
            batch = children[i : i + batch_size]
            log.info("Summarizing batch %d/%d (%d sessions)", i // batch_size + 1, -(-len(children) // batch_size), len(batch))

            try:
                summaries = batch_summarize(batch)
                all_summaries.extend(summaries)
            except SummarizationError as e:
                log.error("Summarization failed for batch, aborting cleanup for this parent: %s", e)
                errors += 1
                parent_failed = True
                break  # exit batch loop — do not continue to next batch for this parent

        if parent_failed:
            continue  # skip summary write + transcript move for this parent

        summary_md = generate_summary_md(parent_key, children, all_summaries)

        # Write summary file
        summary_file = SUMMARIES_DIR / f"cleanup_{timestamp}_{parent_key.replace(':', '_')[:40]}.md"
        try:
            summary_file.write_text(summary_md, encoding="utf-8")
            log.info("Summary written: %s", summary_file)
        except OSError as e:
            log.error("Failed to write summary: %s", e)
            errors += 1
            continue

        # Move transcripts to trash — only on successful summarization
        moved = 0
        for child in children:
            if move_to_trash(child["transcript_path"]):
                moved += 1
            else:
                errors += 1

        log.info("Moved %d/%d transcripts to trash", moved, len(children))

    if errors:
        log.warning("Completed with %d errors", errors)
        return 1

    log.info("Cleanup completed successfully.")
    return 0


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Child session cleanup script")
    parser.add_argument("--dry-run", action="store_true", help="Only report, do not clean up")
    parser.add_argument("--threshold", type=int, default=60, help="Done sessions threshold per parent (default: 60)")
    parser.add_argument("--parent-session", type=str, default=None, help="Filter to a specific parent session key")
    args = parser.parse_args()

    try:
        sys.exit(run(args))
    except Exception as e:
        log.exception("Fatal error: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
