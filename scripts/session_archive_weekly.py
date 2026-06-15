#!/usr/bin/env python3
"""Archive old Hermes agent sessions into AI Wiki raw notes.

Default behavior is intentionally local-only:
- select done/failed sessions older than 4 days from xiangyu, zhangliang,
  zhangjuzheng, baiqi, and main
- extract compact, redacted summaries from transcript JSONL
- write AI Wiki raw markdown under ai/raw/记忆系统/session-archive/
- compile/lint/index the AI Wiki batch, then gzip verified transcripts
- persist a pre-delete ledger row before removing the original .jsonl

Use --dry-run to inspect candidates and extracted summaries without writing.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import gzip
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable


WORKSPACE = Path("/Users/loyuruan/.hermes")
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from skills.rainevo.wiki_manager.size_gate import assert_no_compiled_oversize, configured_max_bytes

AGENTS_ROOT = Path("/Users/loyuruan/.hermes/agents")
WIKI_RAW_DIR = WORKSPACE / "skills/rainevo/memory/MacClaw/ai/raw/记忆系统/session-archive"
ARCHIVE_ROOT = Path("/Users/loyuruan/.hermes/archives/session_transcripts")
STATE_DIR = WORKSPACE / "state/session_archive"
LOG_DIR = WORKSPACE / "logs/session_archive"

DEFAULT_AGENTS = ("xiangyu", "zhangliang", "zhangjuzheng", "baiqi", "main")
DEFAULT_STATUSES = ("done", "failed")
CST = timezone(timedelta(hours=8))

SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{12,}"), "<redacted-api-key>"),
    (re.compile(r"xox[a-zA-Z0-9\-]{8,}"), "<redacted-token>"),
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-]{12,}", re.I), "Bearer <redacted>"),
    (re.compile(r"(OPENAI_API_KEY|ANTHROPIC_API_KEY|API_KEY|TOKEN|COOKIE|AUTHORIZATION)\s*=\s*[^\s'\"`]+", re.I), r"\1=<redacted>"),
    (re.compile(r"(postgres|mysql|mongodb)://[^\s'\"`]+", re.I), "<redacted-dsn>"),
    (re.compile(r"\bou_[A-Za-z0-9_]{12,}\b"), "<redacted-user-id>"),
    (re.compile(r"/Users/loyuruan/"), "~/"),
]

PATH_RE = re.compile(
    r"(?:/Users/loyuruan/\.hermes/)?"
    r"(?:(?:skills|scripts|reports|logs|state|archives|memory|rules|cron|config)/"
    r"[A-Za-z0-9_./@+,\-=()\u4e00-\u9fff]+)"
)
VERDICT_RE = re.compile(
    r"(?:\*{0,2}\bverdict\b\*{0,2}\s*[:=]\s*|"
    r"\*{0,2}(?:风险判断|审查结论|结论)\*{0,2}\s*[:：]\s*)"
    r"(pass-with-note|pass-with-risk|clear|note|risk|block|pass|fail)\b",
    re.I,
)
VALUABLE_RE = re.compile(
    r"修复|实现|新增|调整|迁移|归档|清理|复核|验证|失败|风险|"
    r"fix|implement|create|update|migrate|archive|cleanup|cron|wiki|memory|"
    r"verdict|风险判断|审查结论|pass-with|clear|note|risk|block|failed|error|py_compile|pytest",
    re.I,
)
LOW_VALUE_RE = re.compile(r"^\s*(HEARTBEAT_OK|OK|done|完成)\s*$", re.I)


@dataclass(frozen=True)
class SessionMeta:
    agent: str
    key: str
    session_id: str
    status: str
    session_file: Path
    started_at_ms: int | None
    ended_at_ms: int | None
    runtime_ms: int | None
    label: str
    source_hash: str


@dataclass
class TranscriptDigest:
    session: SessionMeta
    first_user: str = ""
    assistant_texts: list[str] = field(default_factory=list)
    tool_summaries: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    verdicts: list[str] = field(default_factory=list)
    redactions: Counter[str] = field(default_factory=Counter)
    line_count: int = 0
    value_score: int = 0


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_from_ms(ms: int | None) -> str:
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(ms / 1000, tz=CST).isoformat()
    except (OSError, OverflowError, ValueError):
        return str(ms)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def iter_session_items(data: Any) -> Iterable[tuple[str, dict[str, Any]]]:
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, dict):
                yield str(key), value
    elif isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "")
            value = item.get("value")
            if key and isinstance(value, dict):
                yield key, value


def load_processed(ledger_path: Path) -> set[tuple[str, str]]:
    processed: set[tuple[str, str]] = set()
    if not ledger_path.exists():
        return processed
    with ledger_path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            session_id = row.get("session_id")
            source_hash = row.get("source_hash")
            cleanup_status = str(row.get("cleanup_status") or "archived_gzip_deleted_original")
            if session_id and source_hash and cleanup_status == "archived_gzip_deleted_original":
                processed.add((str(session_id), str(source_hash)))
    return processed


def discover_candidates(args: argparse.Namespace) -> list[SessionMeta]:
    cutoff_ms = int((utc_now() - timedelta(days=args.older_than_days)).timestamp() * 1000)
    processed = load_processed(args.state_dir / "processed.jsonl")
    candidates: list[SessionMeta] = []

    for agent in args.agents:
        # Per-agent guard: a single agent's discover stage must never abort the
        # whole batch. We already gracefully skip when the agent's sessions.json
        # is missing or unreadable; the outer try/except catches anything else
        # (e.g. malformed meta entries, file disappearing mid-scan, etc.).
        try:
            sessions_json = args.agents_root / agent / "sessions" / "sessions.json"
            if not sessions_json.exists():
                print(f"[WARN] missing sessions index: {sessions_json}", file=sys.stderr)
                continue
            try:
                data = load_json(sessions_json)
            except (json.JSONDecodeError, OSError) as exc:
                print(f"[WARN] failed to read {sessions_json}: {exc}", file=sys.stderr)
                continue

            for key, meta in iter_session_items(data):
                status = str(meta.get("status") or "")
                if status not in args.statuses:
                    continue
                ended_at = meta.get("endedAt") or meta.get("updatedAt")
                if not isinstance(ended_at, int) or ended_at > cutoff_ms:
                    continue
                session_id = str(meta.get("sessionId") or "")
                if not session_id:
                    continue
                raw_session_file = meta.get("sessionFile") or str(args.agents_root / agent / "sessions" / f"{session_id}.jsonl")
                session_file = Path(os.path.expanduser(str(raw_session_file)))
                if session_file.name.endswith(".trajectory.jsonl") or not session_file.exists():
                    continue
                source_hash = sha256_file(session_file)
                if (session_id, source_hash) in processed:
                    continue
                candidates.append(
                    SessionMeta(
                        agent=agent,
                        key=key,
                        session_id=session_id,
                        status=status,
                        session_file=session_file,
                        started_at_ms=meta.get("startedAt") if isinstance(meta.get("startedAt"), int) else meta.get("sessionStartedAt"),
                        ended_at_ms=ended_at,
                        runtime_ms=meta.get("runtimeMs") if isinstance(meta.get("runtimeMs"), int) else None,
                        label=str(meta.get("label") or ""),
                        source_hash=source_hash,
                    )
                )
        except Exception as exc:  # noqa: BLE001 - one bad agent must never abort the batch
            print(f"[WARN] discover failed for agent={agent}: {exc}", file=sys.stderr)
            continue

    candidates.sort(key=lambda item: (item.agent, item.ended_at_ms or 0, item.session_id))
    if args.limit:
        return candidates[: args.limit]
    return candidates


def content_text(content: Any) -> tuple[str, list[str]]:
    texts: list[str] = []
    tool_calls: list[str] = []
    if isinstance(content, str):
        return content.strip(), tool_calls
    if not isinstance(content, list):
        return "", tool_calls

    for block in content:
        if isinstance(block, str):
            texts.append(block)
            continue
        if not isinstance(block, dict):
            continue
        block_type = str(block.get("type") or "")
        if block_type in {"thinking", "redacted_thinking"}:
            continue
        if block_type in {"text", "output_text"}:
            texts.append(str(block.get("text") or ""))
        elif "tool" in block_type.lower() or block.get("toolName") or block.get("name"):
            name = block.get("toolName") or block.get("name") or block.get("recipient_name") or block_type
            args = block.get("arguments") or block.get("input") or block.get("params") or ""
            tool_calls.append(f"{name}({compact(str(args), 160)})")
    return "\n".join(t for t in texts if t).strip(), tool_calls


def compact(text: str, limit: int = 500) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    keep = max(20, (limit - 15) // 2)
    return f"{text[:keep]} ... {text[-keep:]}"


def redact(text: str, counts: Counter[str]) -> str:
    result = text
    for pattern, replacement in SECRET_PATTERNS:
        result, n = pattern.subn(replacement, result)
        if n:
            counts[pattern.pattern[:32]] += n
    return result


def parse_transcript(session: SessionMeta) -> TranscriptDigest:
    digest = TranscriptDigest(session=session)
    path_hits: set[str] = set()
    verdict_hits: set[str] = set()

    with session.session_file.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            digest.line_count += 1
            try:
                obj = json.loads(raw_line)
            except json.JSONDecodeError:
                continue

            msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj
            role = str(msg.get("role") or obj.get("role") or "")
            text, tool_calls = content_text(msg.get("content"))
            if not text and isinstance(obj.get("text"), str):
                text = obj["text"]
            if text:
                text = redact(text, digest.redactions)
                for match in PATH_RE.findall(text):
                    path_hits.add(match.replace("/Users/loyuruan/.hermes/", ""))
                for match in VERDICT_RE.findall(text):
                    verdict_hits.add(match.lower())

            if role == "user" and text and not digest.first_user:
                digest.first_user = compact(text, 900)
            elif role == "assistant" and text:
                if not LOW_VALUE_RE.match(text):
                    digest.assistant_texts.append(compact(text, 900))

            for call in tool_calls:
                digest.tool_summaries.append(redact(call, digest.redactions))

            details = obj.get("details") if isinstance(obj.get("details"), dict) else {}
            exit_code = details.get("exitCode")
            is_error = bool(details.get("isError") or obj.get("isError"))
            error_msg = obj.get("errorMessage") or msg.get("errorMessage") or details.get("error")
            stop_reason = msg.get("stopReason") or obj.get("stopReason")
            if exit_code not in (None, 0) or is_error or error_msg or stop_reason == "error":
                digest.errors.append(
                    compact(
                        f"exitCode={exit_code} isError={is_error} stopReason={stop_reason} error={error_msg or ''}",
                        240,
                    )
                )

    digest.assistant_texts = digest.assistant_texts[-5:]
    digest.tool_summaries = digest.tool_summaries[:20]
    digest.paths = sorted(path_hits)[:30]
    digest.verdicts = sorted(verdict_hits)
    digest.errors = digest.errors[:20]
    digest.value_score = score_digest(digest)
    return digest


def score_digest(digest: TranscriptDigest) -> int:
    combined = "\n".join([digest.first_user, *digest.assistant_texts, *digest.paths, *digest.errors, *digest.verdicts])
    if not combined.strip():
        return 0
    if LOW_VALUE_RE.match(combined.strip()):
        return 0

    score = 0
    if VALUABLE_RE.search(combined):
        score += 2
    if digest.session.status == "failed":
        score += 2
    if digest.paths:
        score += min(2, len(digest.paths))
    if digest.errors:
        score += 2
    if digest.verdicts:
        score += 2
    if digest.assistant_texts:
        score += 1
    if digest.tool_summaries:
        score += 1
    return min(score, 10)


def week_label(dt: datetime) -> str:
    year, week, _ = dt.isocalendar()
    return f"{year}-W{week:02d}"


def batch_label(dt: datetime) -> str:
    return dt.astimezone(CST).strftime("%Y%m%dT%H%M%S%z")


def archive_path_for(session: SessionMeta, run_dt: datetime) -> Path:
    return ARCHIVE_ROOT / week_label(run_dt.astimezone(CST)) / session.agent / f"{session.session_id}.jsonl.gz"


def raw_path_for(agent: str, run_dt: datetime, raw_dir: Path) -> Path:
    label = week_label(run_dt.astimezone(CST))
    return raw_dir / f"{label}-{agent}-{batch_label(run_dt)}.md"


def render_raw(agent: str, digests: list[TranscriptDigest], run_dt: datetime) -> str:
    label = week_label(run_dt.astimezone(CST))
    generated_at = run_dt.isoformat()
    today = run_dt.astimezone(CST).date().isoformat()
    sources = "\n".join(f'  - "session:{d.session.agent}:{d.session.session_id}"' for d in digests)
    lines = [
        "---",
        f'title: "Session Archive {label} {agent}"',
        'type: "source-summary"',
        'domain: "ai"',
        'category: "记忆系统"',
        "sources:",
        sources or '  - "session:none"',
        "provenance:",
        '  workflow: "session_archive_weekly"',
        f'  agent: "{agent}"',
        f'  source_root: "~/.hermes/agents/{agent}/sessions"',
        f"  session_count: {len(digests)}",
        f'  generated_at: "{generated_at}"',
        f'created: "{today}"',
        f'updated: "{today}"',
        'status: "raw"',
        'confidence: "medium"',
        'generated_by: "session_archive_weekly.py"',
        "tags:",
        "  - ai",
        "  - session-archive",
        "  - operations",
        "  - memory",
        "---",
        "",
        f"# Session Archive {label} {agent}",
        "",
        "## 摘要",
        f"- 本文件由 `scripts/session_archive_weekly.py` 从 `{agent}` 超过 4 天的 done/failed session 本地提取生成。",
        f"- 本批次入库 session 数：{len(digests)}。",
        "",
        "## 可复用知识",
    ]

    for idx, digest in enumerate(digests, start=1):
        session_ref = f"session:{digest.session.agent}:{digest.session.session_id}"
        lines.extend(
            [
                f"### K{idx}. {compact(digest.first_user or digest.session.label or digest.session.session_id, 80)}",
                f"- 结论：{compact(' / '.join(digest.assistant_texts[-2:]) or '无明确 assistant 结论，保留为 session 线索。', 700)}",
                f"- 适用场景：{infer_scene(digest)}",
                f"- 操作/命令：{compact('; '.join(digest.tool_summaries[:5]) or '未提取到工具调用。', 400)}",
                f"- 证据：{session_ref}",
                "",
            ]
        )

    lines.extend(["## 配置与流程变更"])
    for digest in digests:
        if digest.paths:
            lines.append(f"- `{digest.session.session_id}`: " + ", ".join(f"`{p}`" for p in digest.paths[:10]))
    if lines[-1] == "## 配置与流程变更":
        lines.append("- 本批次未提取到明确文件路径。")

    lines.extend(["", "## 问题解决方案"])
    for digest in digests:
        if digest.errors or digest.session.status == "failed":
            lines.append(f"- `{digest.session.session_id}`: status={digest.session.status}; " + compact("; ".join(digest.errors), 500))
    if lines[-1] == "## 问题解决方案":
        lines.append("- 本批次未提取到明确错误修复链路。")

    lines.extend(["", "## 失败模式"])
    for digest in digests:
        if digest.session.status == "failed" or digest.errors:
            lines.append(f"- `{digest.session.session_id}`: {compact('; '.join(digest.errors) or 'failed session', 500)}")
    if lines[-1] == "## 失败模式":
        lines.append("- 未发现 failed session 或显式错误信号。")

    lines.extend(
        [
            "",
            "## 来源会话",
            "| session | status | started | ended | score | archive |",
            "|---|---|---:|---:|---:|---|",
        ]
    )
    for digest in digests:
        archive_path = archive_path_for(digest.session, run_dt)
        try:
            archive_rel = archive_path.relative_to(WORKSPACE)
        except ValueError:
            archive_rel = Path(os.path.relpath(archive_path, WORKSPACE.parent))
        lines.append(
            "| "
            f"`session:{digest.session.agent}:{digest.session.session_id}` | "
            f"{digest.session.status} | "
            f"{iso_from_ms(digest.session.started_at_ms)} | "
            f"{iso_from_ms(digest.session.ended_at_ms)} | "
            f"{digest.value_score} | "
            f"`{archive_rel}` |"
        )
    lines.append("")
    return "\n".join(lines)


def enforce_raw_size_budget(text: str, *, max_bytes: int | None = None) -> str:
    limit = max_bytes or configured_max_bytes()
    if len(text.encode("utf-8")) <= limit:
        return text
    notice = (
        "\n\n## 体积截断说明\n\n"
        "本次 session archive 摘要超过 50KB，已保留头部、可复用知识和前部来源；"
        "完整 transcript 仅保存在 vault 外 gzip 归档。\n"
    )
    budget = max(1024, limit - len(notice.encode("utf-8")) - 1024)
    kept: list[str] = []
    used = 0
    for line in text.splitlines():
        encoded = (line + "\n").encode("utf-8")
        if used + len(encoded) > budget:
            break
        kept.append(line)
        used += len(encoded)
    return "\n".join(kept).rstrip() + notice


def infer_scene(digest: TranscriptDigest) -> str:
    text = "\n".join([digest.first_user, *digest.assistant_texts, *digest.paths]).lower()
    if "cron" in text or "定时" in text:
        return "cron 调度、周期任务维护。"
    if "wiki" in text or "memory" in text or "记忆" in text:
        return "AI Wiki 与记忆系统维护。"
    if "verdict" in text or "复核" in text:
        return "多角色协作复核与验收。"
    if "pytest" in text or "py_compile" in text or "测试" in text:
        return "代码实现后的验证闭环。"
    return "Hermes agent 会话经验复用。"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_path = Path(tmp.name)
    tmp_path.replace(path)
    fsync_dir(path.parent)


def fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def gzip_verify_copy(source: Path, destination: Path, expected_hash: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(destination.suffix + ".tmp")
    try:
        with source.open("rb") as src, gzip.open(tmp, "wb", compresslevel=9) as dst:
            shutil.copyfileobj(src, dst)
        with tmp.open("ab") as fh:
            fh.flush()
            os.fsync(fh.fileno())
        h = hashlib.sha256()
        with gzip.open(tmp, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest() != expected_hash:
            raise RuntimeError(f"gzip verification hash mismatch for {source}")
        tmp.replace(destination)
        fsync_dir(destination.parent)
    finally:
        if tmp.exists():
            tmp.unlink()


def durable_unlink(path: Path) -> None:
    parent = path.parent
    path.unlink()
    fsync_dir(parent)


@contextmanager
def archive_lock(lock_path: Path) -> Iterable[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w", encoding="utf-8") as lockf:
        try:
            fcntl.flock(lockf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise RuntimeError(f"session_archive_weekly is already running: {lock_path}") from exc
            raise
        lockf.seek(0)
        lockf.truncate()
        lockf.write(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "host": socket.gethostname(),
                    "started_at": utc_now().isoformat(),
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            + "\n"
        )
        lockf.flush()
        os.fsync(lockf.fileno())
        yield


def run_command(command: list[str], *, cwd: Path) -> dict[str, Any]:
    started = utc_now()
    proc = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, check=False)
    finished = utc_now()
    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    if stdout:
        print(stdout)
    if stderr:
        print(stderr, file=sys.stderr)
    return {
        "command": command,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "returncode": proc.returncode,
        "stdout_tail": compact(stdout, 1200),
        "stderr_tail": compact(stderr, 1200),
    }


def is_wiki_compile_command(command: list[str]) -> bool:
    return any(str(arg).strip().lower() in {"compile", "pipeline"} for arg in command)


def run_wiki_pipeline(args: argparse.Namespace, raw_files: dict[str, Path]) -> list[dict[str, Any]]:
    if not raw_files:
        print("[WIKI] no raw files written; skipping compile/lint/index")
        return []

    WIKI_MODULE = "skills.rainevo.cli"
    commands = [
        [sys.executable, "-m", WIKI_MODULE, "wiki", "compile", "--domain", "ai",
         "--raw-dir", str(args.wiki_raw_dir), "--peak-behavior", "normal"],
        [sys.executable, "-m", WIKI_MODULE, "wiki", "lint", "--domain", "ai"],
        [sys.executable, "-m", WIKI_MODULE, "wiki", "index", "--domain", "ai"],
    ]
    results: list[dict[str, Any]] = []
    for command in commands:
        print("[WIKI] " + " ".join(command))
        result = run_command(command, cwd=WORKSPACE)
        results.append(result)
        if result["returncode"] != 0:
            raise RuntimeError(f"wiki pipeline failed: {' '.join(command)}")
        if is_wiki_compile_command(command):
            assert_no_compiled_oversize(WORKSPACE / "skills/rainevo/memory/MacClaw/ai/compiled")
    return results


def processed_row(
    digest: TranscriptDigest,
    *,
    run_dt: datetime,
    raw_file: Path | None,
    archive_path: Path,
    cleanup_status: str,
) -> dict[str, Any]:
    session = digest.session
    return {
        "ts": run_dt.isoformat(),
        "agent": session.agent,
        "session_key": session.key,
        "session_id": session.session_id,
        "status": session.status,
        "source_hash": session.source_hash,
        "raw_file": str(raw_file.relative_to(WORKSPACE)) if raw_file and raw_file.is_relative_to(WORKSPACE) else str(Path(os.path.relpath(raw_file, WORKSPACE.parent))) if raw_file else "",
        "archive_path": str(archive_path.relative_to(WORKSPACE)) if archive_path.is_relative_to(WORKSPACE) else str(Path(os.path.relpath(archive_path, WORKSPACE.parent))),
        "value_score": digest.value_score,
        "cleanup_status": cleanup_status,
        "wiki_written": bool(raw_file),
    }


def run_archive(args: argparse.Namespace) -> int:
    run_dt = utc_now()
    candidates = discover_candidates(args)
    print(f"session_archive_weekly dry_run={args.dry_run} older_than_days={args.older_than_days}")
    print(f"candidates={len(candidates)} agents={','.join(args.agents)} statuses={','.join(args.statuses)}")
    for agent, count in sorted(Counter(c.agent for c in candidates).items()):
        print(f"- {agent}: {count}")

    digests: list[TranscriptDigest] = []
    failed = 0
    for session in candidates:
        try:
            digest = parse_transcript(session)
            digests.append(digest)
        except Exception as exc:  # noqa: BLE001 - continue batch and record failure
            failed += 1
            print(f"[ERROR] parse failed {session.agent}/{session.session_id}: {exc}", file=sys.stderr)
            if not args.dry_run:
                append_jsonl(
                    args.state_dir / "failed.jsonl",
                    {
                        "ts": run_dt.isoformat(),
                        "stage": "parse",
                        "agent": session.agent,
                        "session_id": session.session_id,
                        "session_file": str(session.session_file),
                        "source_hash": session.source_hash,
                        "error": str(exc),
                    },
                )

    if args.dry_run:
        print("\n[DRY RUN] candidate extraction summary")
        for digest in digests:
            print(
                f"- {digest.session.agent}/{digest.session.session_id} "
                f"status={digest.session.status} ended={iso_from_ms(digest.session.ended_at_ms)} "
                f"score={digest.value_score} lines={digest.line_count}"
            )
            print(f"  task: {compact(digest.first_user, 220) or '(none)'}")
            conclusion = compact(' / '.join(digest.assistant_texts[-2:]), 260)
            if conclusion:
                print(f"  summary: {conclusion}")
            if digest.paths:
                print(f"  paths: {', '.join(digest.paths[:5])}")
            if digest.errors:
                print(f"  errors: {compact('; '.join(digest.errors), 220)}")
        print(f"\n[DRY RUN] parsed={len(digests)} parse_failed={failed}; no files changed")
        return 0 if failed == 0 else 1

    args.wiki_raw_dir.mkdir(parents=True, exist_ok=True)
    args.state_dir.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    grouped: dict[str, list[TranscriptDigest]] = defaultdict(list)
    archive_only: list[TranscriptDigest] = []
    for digest in digests:
        if digest.value_score >= args.min_wiki_score:
            grouped[digest.session.agent].append(digest)
        else:
            archive_only.append(digest)

    raw_files: dict[str, Path] = {}
    for agent, agent_digests in sorted(grouped.items()):
        raw_path = raw_path_for(agent, run_dt, args.wiki_raw_dir)
        atomic_write(raw_path, enforce_raw_size_budget(render_raw(agent, agent_digests, run_dt)))
        raw_files[agent] = raw_path
        print(f"[WRITE] raw {raw_path} sessions={len(agent_digests)}")

    try:
        pipeline_results = run_wiki_pipeline(args, raw_files)
        if pipeline_results:
            append_jsonl(
                args.state_dir / "pipeline.jsonl",
                {
                    "ts": run_dt.isoformat(),
                    "stage": "wiki_pipeline",
                    "raw_files": [str(path.relative_to(WORKSPACE)) if path.is_relative_to(WORKSPACE) else str(Path(os.path.relpath(path, WORKSPACE.parent))) for path in raw_files.values()],
                    "results": pipeline_results,
                    "status": "ok",
                },
            )
    except Exception as exc:  # noqa: BLE001 - keep original transcripts when Wiki pipeline is not healthy
        failed += 1
        append_jsonl(
            args.state_dir / "failed.jsonl",
            {
                "ts": run_dt.isoformat(),
                "stage": "wiki_pipeline",
                "raw_files": [str(path.relative_to(WORKSPACE)) if path.is_relative_to(WORKSPACE) else str(Path(os.path.relpath(path, WORKSPACE.parent))) for path in raw_files.values()],
                "error": str(exc),
            },
        )
        print(f"[ERROR] wiki pipeline failed before transcript cleanup: {exc}", file=sys.stderr)
        print(
            "summary: "
            f"candidates={len(candidates)} parsed={len(digests)} raw_files={len(raw_files)} "
            f"archived=0 archive_only_low_score={len(archive_only)} failed={failed}"
        )
        return 1

    archived = 0
    for digest in digests:
        session = digest.session
        raw_file = raw_files.get(session.agent) if digest.value_score >= args.min_wiki_score else None
        archive_path = archive_path_for(session, run_dt)
        try:
            gzip_verify_copy(session.session_file, archive_path, session.source_hash)
            append_jsonl(
                args.state_dir / "processed.jsonl",
                processed_row(
                    digest,
                    run_dt=run_dt,
                    raw_file=raw_file,
                    archive_path=archive_path,
                    cleanup_status="ledgered_archive_verified_pending_delete",
                ),
            )
            durable_unlink(session.session_file)
            append_jsonl(
                args.state_dir / "processed.jsonl",
                processed_row(
                    digest,
                    run_dt=run_dt,
                    raw_file=raw_file,
                    archive_path=archive_path,
                    cleanup_status="archived_gzip_deleted_original",
                ),
            )
            archived += 1
            try:
                print(f"[ARCHIVE] {session.agent}/{session.session_id} -> {archive_path.relative_to(WORKSPACE)}")
            except ValueError:
                print(f"[ARCHIVE] {session.agent}/{session.session_id} -> {Path(os.path.relpath(archive_path, WORKSPACE.parent))}")
        except Exception as exc:  # noqa: BLE001 - preserve original on failure
            failed += 1
            append_jsonl(
                args.state_dir / "failed.jsonl",
                {
                    "ts": run_dt.isoformat(),
                    "stage": "archive",
                    "agent": session.agent,
                    "session_id": session.session_id,
                    "session_file": str(session.session_file),
                    "source_hash": session.source_hash,
                    "error": str(exc),
                },
            )
            print(f"[ERROR] archive failed {session.agent}/{session.session_id}: {exc}", file=sys.stderr)

    print(
        "summary: "
        f"candidates={len(candidates)} parsed={len(digests)} raw_files={len(raw_files)} "
        f"archived={archived} archive_only_low_score={len(archive_only)} failed={failed}"
    )
    return 0 if failed == 0 else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Archive old Hermes sessions into AI Wiki raw notes.")
    parser.add_argument("--agents", nargs="+", default=list(DEFAULT_AGENTS), help="Agent IDs to scan.")
    parser.add_argument("--statuses", nargs="+", default=list(DEFAULT_STATUSES), help="Session statuses to include.")
    parser.add_argument("--older-than-days", type=int, default=4, help="Only include sessions ended more than N days ago.")
    parser.add_argument("--min-wiki-score", type=int, default=1, help="Minimum value score required for Wiki raw inclusion.")
    parser.add_argument("--dry-run", action="store_true", help="List candidates and extracted summaries without writing.")
    parser.add_argument("--limit", type=int, default=0, help="Limit candidates, primarily for testing.")
    parser.add_argument("--agents-root", type=Path, default=AGENTS_ROOT)
    parser.add_argument("--wiki-raw-dir", type=Path, default=WIKI_RAW_DIR)
    parser.add_argument("--state-dir", type=Path, default=STATE_DIR)
    parser.add_argument("--stage", choices=("discover", "summarize", "write", "compile", "archive", "all"), default="all",
                        help="Run only a specific stage (default: all)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    args.agents_root = args.agents_root.expanduser()
    args.wiki_raw_dir = args.wiki_raw_dir.expanduser()
    args.state_dir = args.state_dir.expanduser()

    stage = args.stage or "all"
    is_all = stage == "all"

    if args.dry_run and is_all:
        return run_archive(args)

    if is_all:
        try:
            with archive_lock(args.state_dir / ".lock"):
                return run_archive(args)
        except RuntimeError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2

    # Stage-specific execution
    if stage == "discover":
        candidates = discover_candidates(args)
        print(json.dumps({
            "stage": "discover",
            "total": len(candidates),
            "by_agent": dict(sorted(Counter(c.agent for c in candidates).items())),
        }, ensure_ascii=False, indent=2))
        return 0

    args.state_dir.mkdir(parents=True, exist_ok=True)
    try:
        with archive_lock(args.state_dir / ".lock"):
            run_dt = utc_now()
            candidates = discover_candidates(args)

            if stage == "summarize":
                digests = [parse_transcript(s) for s in candidates]
                report = {
                    "stage": "summarize",
                    "total": len(candidates),
                    "digests": [{
                        "session_id": d.session.session_id,
                        "agent": d.session.agent,
                        "status": d.session.status,
                        "value_score": d.value_score,
                        "line_count": d.line_count,
                        "first_user": d.first_user[:200] if d.first_user else "",
                        "verdicts": d.verdicts,
                    } for d in digests],
                }
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 0

            if stage == "write":
                digests = [parse_transcript(s) for s in candidates]
                args.wiki_raw_dir.mkdir(parents=True, exist_ok=True)
                grouped: dict[str, list] = defaultdict(list)
                for d in digests:
                    if d.value_score >= args.min_wiki_score:
                        grouped[d.session.agent].append(d)
                raw_files = {}
                for agent, agent_digests in sorted(grouped.items()):
                    raw_path = raw_path_for(agent, run_dt, args.wiki_raw_dir)
                    atomic_write(raw_path, enforce_raw_size_budget(render_raw(agent, agent_digests, run_dt)))
                    raw_files[agent] = str(raw_path.relative_to(WORKSPACE) if raw_path.is_relative_to(WORKSPACE) else os.path.relpath(raw_path, str(WORKSPACE.parent)))
                print(json.dumps({"stage": "write", "raw_files": raw_files, "total": len(raw_files)}, ensure_ascii=False, indent=2))
                return 0

            if stage == "compile":
                raw_files = {}
                for path in sorted(args.wiki_raw_dir.rglob("*.md")):
                    agent = path.stem.split("-")[-1] if "-" in path.stem else "unknown"
                    raw_files[agent] = path
                if not raw_files:
                    print(json.dumps({"stage": "compile", "raw_files": {}, "results": []}, ensure_ascii=False))
                    return 0
                results = run_wiki_pipeline(args, raw_files)
                print(json.dumps({"stage": "compile", "raw_files": {k: str(v.relative_to(WORKSPACE) if v.is_relative_to(WORKSPACE) else v) for k, v in raw_files.items()}, "results": results}, ensure_ascii=False, indent=2))
                return 0

            if stage == "archive":
                digests = [parse_transcript(s) for s in candidates]
                archived = 0
                for d in digests:
                    session = d.session
                    archive_path = archive_path_for(session, run_dt)
                    try:
                        gzip_verify_copy(session.session_file, archive_path, session.source_hash)
                        archived += 1
                    except Exception as exc:
                        append_jsonl(args.state_dir / "failed.jsonl", {
                            "ts": run_dt.isoformat(), "stage": "archive",
                            "agent": session.agent, "session_id": session.session_id,
                            "error": str(exc),
                        })
                print(json.dumps({"stage": "archive", "archived": archived, "total": len(digests)}, ensure_ascii=False, indent=2))
                return 0

            return 0
    except RuntimeError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
