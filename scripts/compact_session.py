#!/usr/bin/env python3
from __future__ import annotations

import errno
import fcntl
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HOME = Path.home()
HERMES_DIR = HOME / ".hermes"
WORKSPACE = HERMES_DIR
AGENTS_ROOT = HERMES_DIR / "agents"
LOCK_FILE = HERMES_DIR / "tmp" / "compact_session.lock"
LOG_DIR = HERMES_DIR / "logs"
RUNS_LOG = LOG_DIR / "compact_session_runs.jsonl"
WARN_LOG = LOG_DIR / "session_warnings.log"
MAIN_SESSION_ID_FALLBACK = "c32be646-ffbc-46b1-b2bd-fa99e7cb3967"
DEFAULT_AGENTS = ("main",)
KEEP_RECENT_EVENTS = 60
EVENT_THRESHOLD = 200
SIZE_THRESHOLD = 1_000_000
WARN_EVENT_THRESHOLD = 150
WARN_SIZE_THRESHOLD = 800_000
LOCK_STALE_GRACE_SECONDS = 60
ROLE_THRESHOLDS = {
    "qinglong": {
        "event": 80,
        "size": 300_000,
        "warn_event": 60,
        "warn_size": 220_000,
    },
}
SUMMARY_CHAR_LIMIT = 320
TOOL_RESULT_LIMIT = 160


@dataclass
class Summary:
    agent: str
    started_at: str
    finished_at: str
    host: str
    pid: int
    session_id: str
    original_events: int
    original_size: int
    compacted: bool
    warning_only: bool
    summary_events: int
    kept_recent_events: int
    backup_path: str
    notes: List[str]
    skipped: bool = False


class CompactError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sessions_dir(agent: str) -> Path:
    return AGENTS_ROOT / agent / "sessions"


def sessions_json(agent: str) -> Path:
    return sessions_dir(agent) / "sessions.json"


def main_session_key(agent: str) -> str:
    return f"agent:{agent}:main"


def load_sessions_json(agent: str) -> Dict[str, Any]:
    path = sessions_json(agent)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def session_id(agent: str) -> str:
    agent_sessions_dir = sessions_dir(agent)
    data = load_sessions_json(agent)
    item = data.get(main_session_key(agent), {})
    sid = item.get("sessionId")
    if sid and (agent_sessions_dir / f"{sid}.jsonl").exists():
        return sid
    session_file = item.get("sessionFile")
    if session_file:
        path = Path(session_file)
        if path.exists() and path.parent == agent_sessions_dir:
            return path.stem
    # fallback: find the largest .jsonl file in sessions dir
    candidates = [p for p in agent_sessions_dir.glob("*.jsonl") if p.is_file() and not p.name.endswith(".trajectory.jsonl")]
    if candidates:
        largest = max(candidates, key=lambda p: p.stat().st_size)
        return largest.stem
    if agent == "main":
        return MAIN_SESSION_ID_FALLBACK
    raise CompactError(f"{agent} main session id not found")


def run_compact_pre_sync(notes: List[str]) -> None:
    script = WORKSPACE / "scripts" / "compact_pre_sync.py"
    if not script.exists():
        notes.append(f"compaction pre-sync 脚本不存在，跳过：{script}")
        return
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(WORKSPACE),
            capture_output=True,
            text=True,
            check=False,
        )
    except Exception as exc:
        raise CompactError(f"执行 compact_pre_sync.py 失败：{exc}") from exc
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        detail = stderr or stdout or f"returncode={proc.returncode}"
        raise CompactError(f"compact_pre_sync.py 失败：{detail}")
    if stdout:
        try:
            payload = json.loads(stdout)
            notes.append(
                "compaction pre-sync 完成："
                f"snapshot={payload.get('snapshotPath', '')}, pending={payload.get('pendingResultsCount', 0)}, removed_old={payload.get('removedOldSnapshots', 0)}"
            )
        except json.JSONDecodeError:
            notes.append(f"compaction pre-sync 完成：{safe_text(stdout)}")
    if stderr:
        notes.append("compact_pre_sync stderr: " + safe_text(stderr))



def ensure_state_fresh(agent: str, notes: List[str]) -> None:
    if agent != "main":
        notes.append(f"{agent} 跳过 SESSION-STATE 新鲜度检查")
        return
    state_file = WORKSPACE / "SESSION-STATE.md"
    today_file = WORKSPACE / "memory" / f"{date.today().isoformat()}.md"
    if not state_file.exists() or state_file.stat().st_size == 0:
        notes.append("SESSION-STATE.md 缺失或为空，跳过新鲜度检查")
        return
    if not today_file.exists():
        notes.append(f"当天 memory 文件不存在，跳过新鲜度检查：{today_file}")
        return
    now = time.time()
    if now - state_file.stat().st_mtime > 86400:
        notes.append("SESSION-STATE.md 超过24小时未更新，跳过新鲜度检查")
        return
    if now - today_file.stat().st_mtime > 86400:
        notes.append("当天 memory 文件超过24小时未更新，跳过新鲜度检查")
        return
    notes.append("SESSION-STATE.md 与当天 memory 文件已通过新鲜度检查")


def ensure_no_active_tasks(agent: str, notes: List[str]) -> None:
    agent_sessions_dir = sessions_dir(agent)
    lock_files = [p for p in agent_sessions_dir.glob("*.jsonl.lock") if p.exists()]
    now = time.time()
    blocking: List[Path] = []
    stale: List[str] = []
    for path in lock_files:
        age_seconds = max(0, now - path.stat().st_mtime)
        max_hold_seconds = 30 * 60
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            max_hold_ms = payload.get("maxHoldMs")
            if isinstance(max_hold_ms, (int, float)) and max_hold_ms > 0:
                max_hold_seconds = max_hold_ms / 1000
        except (OSError, json.JSONDecodeError):
            pass
        if age_seconds <= max_hold_seconds + LOCK_STALE_GRACE_SECONDS:
            blocking.append(path)
        else:
            stale.append(f"{path.name}(age={int(age_seconds)}s)")
    if blocking:
        raise CompactError(f"{agent} 检测到新鲜任务锁文件，禁止压缩：" + ", ".join(p.name for p in blocking))
    if stale:
        notes.append(f"{agent} 仅发现过期锁，未阻塞压缩：" + ", ".join(stale))
    else:
        notes.append(f"{agent} 未发现阻塞性活跃任务锁文件")


def safe_text(value: Any, limit: int = SUMMARY_CHAR_LIMIT) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, ensure_ascii=False)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def content_text_blocks(content: Any) -> List[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, dict):
        text = content.get("text")
        return [text] if isinstance(text, str) else []
    if not isinstance(content, list):
        return []
    text_bits: List[str] = []
    for item in content:
        if isinstance(item, str):
            text_bits.append(item)
        elif isinstance(item, dict) and item.get("type") == "text":
            text_bits.append(item.get("text", ""))
    return text_bits


def summarize_message_event(event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    message = event.get("message", {})
    role = message.get("role")
    content = message.get("content", [])
    if role == "user":
        return {"role": role, "summary": safe_text(" ".join(content_text_blocks(content)))}
    if role == "assistant":
        text_bits = content_text_blocks(content)
        tool_calls = []
        for item in content if isinstance(content, list) else []:
            if not isinstance(item, dict):
                continue
            t = item.get("type")
            if t == "toolCall":
                tool_calls.append(f"{item.get('name')}({safe_text(item.get('arguments', {}), 80)})")
        payload = []
        if text_bits:
            payload.append(safe_text(" ".join(text_bits)))
        if tool_calls:
            payload.append("toolCalls=" + "; ".join(tool_calls[:3]))
        return {"role": role, "summary": safe_text(" | ".join(payload))}
    if role == "toolResult":
        return {
            "role": role,
            "toolName": message.get("toolName"),
            "summary": safe_text(" ".join(content_text_blocks(content)), TOOL_RESULT_LIMIT),
        }
    return None


def build_summary_block(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    summary_items: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    for event in events:
        etype = event.get("type", "unknown")
        counts[etype] = counts.get(etype, 0) + 1
        if etype == "message":
            item = summarize_message_event(event)
            if item:
                summary_items.append(item)
        elif etype in {"model_change", "thinking_level_change", "custom"}:
            summary_items.append({"type": etype, "summary": safe_text(event)})
    compact_event = {
        "type": "custom",
        "customType": "compacted-summary",
        "timestamp": utc_now(),
        "data": {
            "range": {"events": len(events)},
            "counts": counts,
            "items": summary_items,
            "note": "Earlier history compacted; raw tool outputs truncated to summaries.",
        },
    }
    return compact_event


def parse_events(path: Path) -> List[Tuple[str, Dict[str, Any]]]:
    rows = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line.strip():
                continue
            rows.append((line, json.loads(line)))
    return rows


def count_events(path: Path) -> int:
    count = 0
    with path.open("rb") as fh:
        for line in fh:
            if line.strip():
                count += 1
    return count


def emit_warning(agent: str, session_path: Path, detail: str) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "timestamp": utc_now(),
        "level": "warning",
        "kind": "main_session_near_threshold",
        "agent": agent,
        "path": str(session_path),
        "detail": detail,
    }
    with WARN_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False) + "\n")


def thresholds_for_agent(agent: str) -> Dict[str, int]:
    return ROLE_THRESHOLDS.get(
        agent,
        {
            "event": EVENT_THRESHOLD,
            "size": SIZE_THRESHOLD,
            "warn_event": WARN_EVENT_THRESHOLD,
            "warn_size": WARN_SIZE_THRESHOLD,
        },
    )


def assess_thresholds(agent: str, path: Path, notes: List[str]) -> Tuple[int, int, bool]:
    thresholds = thresholds_for_agent(agent)
    event_threshold = thresholds["event"]
    size_threshold = thresholds["size"]
    warn_event_threshold = thresholds["warn_event"]
    warn_size_threshold = thresholds["warn_size"]
    size = path.stat().st_size
    events = count_events(path)
    needs_compact = events > event_threshold or size > size_threshold
    if needs_compact:
        notes.append(
            f"达到压缩阈值：events={events}/{event_threshold}, size={size}/{size_threshold}"
        )
        return events, size, True
    near = events >= warn_event_threshold or size >= warn_size_threshold
    if near:
        detail = (
            f"session nearing compact threshold: events={events}/{event_threshold}, "
            f"size={size}/{size_threshold}, warn_at={warn_event_threshold}|{warn_size_threshold}"
        )
        notes.append("预警：" + detail)
        emit_warning(agent, path, detail)
    else:
        notes.append(f"未达到压缩/预警阈值：events={events}, size={size}")
    return events, size, False


def compact(agent: str, path: Path, notes: List[str]) -> Summary:
    events_count, size, needs_compact = assess_thresholds(agent, path, notes)
    if not needs_compact:
        thresholds = thresholds_for_agent(agent)
        warning_only = events_count >= thresholds["warn_event"] or size >= thresholds["warn_size"]
        return Summary(
            agent=agent,
            started_at=utc_now(),
            finished_at=utc_now(),
            host=socket.gethostname(),
            pid=os.getpid(),
            session_id=path.stem,
            original_events=events_count,
            original_size=size,
            compacted=False,
            warning_only=warning_only,
            summary_events=0,
            kept_recent_events=min(events_count, KEEP_RECENT_EVENTS),
            backup_path="",
            notes=notes,
        )

    rows = parse_events(path)
    events = [obj for _, obj in rows]
    keep = events[-KEEP_RECENT_EVENTS:]
    head = events[:-KEEP_RECENT_EVENTS]
    summary_event = build_summary_block(head)

    new_events: List[Dict[str, Any]] = []
    if events:
        new_events.append(events[0])
    if len(events) > 1:
        new_events.extend(events[1:4])
    new_events.append(summary_event)
    new_events.extend(keep)

    backup = path.with_suffix(path.suffix + f".backup.{datetime.now().strftime('%Y-%m-%dT%H-%M-%S')}")
    shutil.copy2(path, backup)
    with path.open("w", encoding="utf-8") as fh:
        for event in new_events:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    notes.append(f"已生成备份：{backup}")
    notes.append(f"压缩后事件数：{len(new_events)}")

    return Summary(
        agent=agent,
        started_at=utc_now(),
        finished_at=utc_now(),
        host=socket.gethostname(),
        pid=os.getpid(),
        session_id=path.stem,
        original_events=len(events),
        original_size=size,
        compacted=True,
        warning_only=False,
        summary_events=len(head),
        kept_recent_events=len(keep),
        backup_path=str(backup),
        notes=notes,
    )


def append_run(summary: Summary) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with RUNS_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(asdict(summary), ensure_ascii=False) + "\n")


def notify(message: str) -> None:
    try:
        if sys.platform == "darwin":
            escaped = message.replace('"', '\\"')
            os.system(f"osascript -e 'display notification \"{escaped}\" with title \"Hermes\"'")
        elif sys.platform.startswith("linux") and shutil.which("notify-send"):
            os.system(f"notify-send 'Hermes' '{message}'")
    except Exception:
        pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compact Hermes role main session transcripts.")
    parser.add_argument(
        "--agents",
        nargs="+",
        default=list(DEFAULT_AGENTS),
        help="Role agent ids to compact, default: main.",
    )
    return parser.parse_args()


def _skipped_summary(agent: str, sessions_dir_path: Path, notes: List[str], sid: str = "") -> Summary:
    """Build a skipped Summary when the agent has no session file to compact.

    Used when the agent's sessions directory is missing (ENOENT/OSError) or no
    ``.jsonl`` main session file can be located. The compact run is reported as
    a non-fatal skip so that one missing agent cannot abort the whole batch.
    """
    return Summary(
        agent=agent,
        started_at=utc_now(),
        finished_at=utc_now(),
        host=socket.gethostname(),
        pid=os.getpid(),
        session_id=sid,
        original_events=0,
        original_size=0,
        compacted=False,
        warning_only=False,
        summary_events=0,
        kept_recent_events=0,
        backup_path="",
        notes=notes,
        skipped=True,
    )


def compact_agent(agent: str) -> int:
    notes: List[str] = []
    agent_sessions_dir = sessions_dir(agent)

    # Graceful skip: sessions directory itself is missing (ENONENT/OSError path).
    # Treat as "no session for this agent" rather than letting the run abort.
    if not agent_sessions_dir.exists():
        detail = f"{agent} sessions dir not found: {agent_sessions_dir}"
        notes.append(detail)
        emit_warning(agent, agent_sessions_dir, detail)
        summary = _skipped_summary(agent, agent_sessions_dir, notes)
        append_run(summary)
        print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
        return 0

    try:
        sid = session_id(agent)
    except CompactError as exc:
        # session_id couldn't locate any .jsonl for this agent → skip cleanly.
        notes.append(f"session_id lookup failed: {exc}")
        emit_warning(agent, agent_sessions_dir, str(exc))
        summary = _skipped_summary(agent, agent_sessions_dir, notes)
        append_run(summary)
        print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
        return 0
    except OSError as exc:
        # Race / permissions / ENOENT-during-glob etc. → skip this agent,
        # do not abort the whole batch.
        notes.append(f"sessions dir access failed: {exc}")
        emit_warning(agent, agent_sessions_dir, str(exc))
        summary = _skipped_summary(agent, agent_sessions_dir, notes)
        append_run(summary)
        print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
        return 0

    path = agent_sessions_dir / f"{sid}.jsonl"
    if not path.exists():
        try:
            candidates = [p for p in agent_sessions_dir.glob("*.jsonl") if p.is_file() and not p.name.endswith(".trajectory.jsonl")]
        except OSError as exc:
            notes.append(f"sessions dir glob failed: {exc}")
            emit_warning(agent, agent_sessions_dir, str(exc))
            summary = _skipped_summary(agent, agent_sessions_dir, notes, sid=sid)
            append_run(summary)
            print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
            return 0
        if candidates:
            path = max(candidates, key=lambda p: p.stat().st_size)
            sid = path.stem
        else:
            # No main session .jsonl exists for this agent → graceful skip,
            # record warning, return 0 so the rest of the batch can run.
            detail = f"{agent} main session file not found: {path}"
            notes.append(detail)
            emit_warning(agent, path, detail)
            summary = _skipped_summary(agent, agent_sessions_dir, notes, sid=sid)
            append_run(summary)
            print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
            return 0
    try:
        if agent == "main":
            run_compact_pre_sync(notes)
        ensure_state_fresh(agent, notes)
        ensure_no_active_tasks(agent, notes)
        summary = compact(agent, path, notes)
        summary.started_at = summary.started_at or utc_now()
        summary.finished_at = utc_now()
        append_run(summary)
        notify(f"Hermes {agent} 主会话压缩检查完成：{summary.session_id} compacted={summary.compacted} warning_only={summary.warning_only}")
        print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
        return 0
    except CompactError as exc:
        summary = Summary(
            agent=agent,
            started_at=utc_now(),
            finished_at=utc_now(),
            host=socket.gethostname(),
            pid=os.getpid(),
            session_id=sid,
            original_events=0,
            original_size=path.stat().st_size if path.exists() else 0,
            compacted=False,
            warning_only=False,
            summary_events=0,
            kept_recent_events=0,
            backup_path="",
            notes=notes + [f"ABORT: {exc}"],
        )
        append_run(summary)
        print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
        return 0


def main() -> int:
    args = parse_args()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open("w", encoding="utf-8") as lockf:
        try:
            fcntl.flock(lockf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise SystemExit("compact_session is already running")
            raise
        exit_code = 0
        for agent in args.agents:
            exit_code = max(exit_code, compact_agent(agent))
        return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
