#!/usr/bin/env python3
from __future__ import annotations

import errno
import fcntl
import gzip
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

HOME = Path.home()
HERMES_DIR = HOME / ".hermes"
WORKSPACE_DIR = HERMES_DIR
MEMORY_CONSOLIDATION_DIR = WORKSPACE_DIR / "scripts" / "memory_consolidation"
if str(MEMORY_CONSOLIDATION_DIR) not in sys.path:
    sys.path.insert(0, str(MEMORY_CONSOLIDATION_DIR))
try:
    from fusion_write import fusion_write
    FUSION_WRITE_IMPORT_ERROR: Optional[Exception] = None
except Exception as exc:  # pragma: no cover - best effort import for cleanup path
    fusion_write = None  # type: ignore[assignment]
    FUSION_WRITE_IMPORT_ERROR = exc

AGENTS = ["main", "xiangyu", "baiqi", "zhangliang"]
SESSIONS_DIR = HERMES_DIR / "agents" / "main" / "sessions"
ARCHIVE_DIR = SESSIONS_DIR / "archive"
DELETED_ARCHIVE_DIR = ARCHIVE_DIR / "deleted"
CRON_ARCHIVE_DIR = ARCHIVE_DIR / "cron-run"
SUBAGENT_ARCHIVE_DIR = ARCHIVE_DIR / "subagent"
LOCK_FILE = HERMES_DIR / "tmp" / "maintain_sessions.lock"
LOG_DIR = HERMES_DIR / "logs"
LOG_FILE = LOG_DIR / "maintain_sessions.log"
RUNS_LOG = LOG_DIR / "maintain_sessions_runs.jsonl"
WARN_LOG = LOG_DIR / "session_warnings.log"
SESSIONS_JSON = SESSIONS_DIR / "sessions.json"
SESSION_SUMMARY_DB = HERMES_DIR / "sessions_summary.db"
MAIN_SESSION_KEY = "agent:main:main"
MAIN_SESSION_ID_FALLBACK = "c32be646-ffbc-46b1-b2bd-fa99e7cb3967"
MAIN_EVENT_THRESHOLD = 200
MAIN_SIZE_THRESHOLD = 1_000_000
WARN_RATIO = 0.8

DELETE_AFTER_DAYS = 3
CRON_ARCHIVE_AFTER_DAYS = 7
SUBAGENT_ARCHIVE_AFTER_DAYS = 3
KEEP_RECENT_RUNS = 200
DONE_STATUSES = {"done", "completed", "closed"}
SUMMARY_TRANSCRIPT_LIMIT = 32_000
SUMMARY_LINE_LIMIT = 700
SUMMARY_DB_TIMEOUT = 30
SUMMARY_CONNECTIVITY_TIMEOUT = 45
SUMMARY_DEFAULT_OFFICIAL_BASE_URL = "https://dashscope.aliyuncs.com/api/v1"
SUMMARY_DEFAULT_OFFICIAL_MODEL = "qwen-plus"
SUMMARY_DEFAULT_OPENAI_MODEL = "kimi-k2.5"
SUMMARY_DEFAULT_OPENAI_COMPAT_MODEL = "deepseek-v4-flash"
SUMMARY_DEFAULT_OLLAMA_MODEL = "qwen3:4b"
OLLAMA_EMBEDDING_FAMILIES = {"bert", "bge", "embedding"}
SUMMARY_ENV_CANDIDATES = [
    HERMES_DIR / ".env",
    WORKSPACE_DIR / ".env",
    WORKSPACE_DIR / "dxwx" / ".env",
]

DELETED_RE = re.compile(r"^(?P<base>.+\.jsonl)\.deleted\.(?P<stamp>.+)$")
RESET_RE = re.compile(r"^(?P<base>.+\.jsonl)\.reset\.(?P<stamp>.+)$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
TASK_ID_RE = re.compile(r"#task_[0-9]{8}_[0-9]{3}(?:_[A-Za-z0-9_-]+)?")
VERDICT_RE = re.compile(r"\b(pass-with-risk|pass-with-note|block|fail|pass)\b", re.I)
CODE_PATH_RE = re.compile(
    r"(?:/[A-Za-z0-9._~\-/]+\.(?:py|sh|js|ts|tsx|jsx|json|md|yaml|yml))|(?:[A-Za-z0-9_./-]+\.(?:py|sh|js|ts|tsx|jsx|json|md|yaml|yml))"
)


@dataclass
class ActionRecord:
    action: str
    path: str
    detail: str = ""


@dataclass
class WarningRecord:
    level: str
    kind: str
    path: str
    detail: str


@dataclass
class RunSummary:
    started_at: str
    finished_at: str
    host: str
    pid: int
    summarized_sessions_closed: int
    deleted_files_removed: int
    cron_archived: int
    subagent_archived: int
    orphan_metadata_removed: int
    reset_orphans_removed: int
    kept_active_files: int
    warnings_count: int
    actions: List[Dict[str, str]]
    warnings: List[Dict[str, str]]
    errors: List[str]


class SessionMaintainer:
    def __init__(self, dry_run: bool = False, agent: str = "main") -> None:
        self.dry_run = dry_run
        self.agent = agent
        self.actions: List[ActionRecord] = []
        self.warnings: List[WarningRecord] = []
        self.errors: List[str] = []
        self.sessions_dir = HERMES_DIR / "agents" / self.agent / "sessions"
        self.archive_dir = self.sessions_dir / "archive"
        self.deleted_archive_dir = self.archive_dir / "deleted"
        self.cron_archive_dir = self.archive_dir / "cron-run"
        self.subagent_archive_dir = self.archive_dir / "subagent"
        self.session_trash_dir = self.sessions_dir / ".trash"
        self.sessions_json = self.sessions_dir / "sessions.json"
        self.logger = self._build_logger()
        self._sessions_cache: Optional[Dict[str, Any]] = None
        self._summary_config: Optional[Dict[str, str]] = None

    def _build_logger(self) -> logging.Logger:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        logger = logging.getLogger(f"maintain_sessions.{self.agent}")
        logger.setLevel(logging.INFO)
        logger.handlers.clear()
        formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
        fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
        fh.setFormatter(formatter)
        logger.addHandler(fh)
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(formatter)
        logger.addHandler(sh)
        return logger

    def run(self) -> RunSummary:
        started = utc_now()
        ensure_dirs(
            [
                self.deleted_archive_dir,
                self.cron_archive_dir,
                self.subagent_archive_dir,
                self.session_trash_dir,
                LOG_DIR,
                LOCK_FILE.parent,
            ]
        )
        session_paths, archived_session_ids = self._scan_session_inventory()
        sessions = self._load_sessions_json()
        session_map = self._build_session_index(sessions)
        summarized_closed = self._summarize_done_sessions(session_paths=session_paths, session_map=session_map)

        session_paths, archived_session_ids = self._scan_session_inventory()
        sessions = self._load_sessions_json()
        session_map = self._build_session_index(sessions)

        deleted_removed = self._purge_old_deleted_backups()
        cron_archived = self._archive_old_sessions(kind="cron-run", session_paths=session_paths, session_map=session_map)
        subagent_archived = self._archive_old_sessions(kind="subagent", session_paths=session_paths, session_map=session_map)
        orphan_removed = self._clean_sessions_metadata(active_session_ids=set(session_paths.keys()), archived_session_ids=archived_session_ids)
        reset_removed = self._purge_orphan_reset_files()
        self._check_main_session_status(active_session_paths=session_paths, session_map=session_map)
        kept_active_files = len(session_paths)
        self._notify(
            f"Hermes sessions[{self.agent}] 维护完成：摘要关闭 {summarized_closed}，删除{deleted_removed}，归档cron {cron_archived}，归档subagent {subagent_archived}，清理元数据 {orphan_removed}"
        )
        finished = utc_now()
        summary = RunSummary(
            started_at=started,
            finished_at=finished,
            host=socket.gethostname(),
            pid=os.getpid(),
            summarized_sessions_closed=summarized_closed,
            deleted_files_removed=deleted_removed,
            cron_archived=cron_archived,
            subagent_archived=subagent_archived,
            orphan_metadata_removed=orphan_removed,
            reset_orphans_removed=reset_removed,
            kept_active_files=kept_active_files,
            warnings_count=len(self.warnings),
            actions=[asdict(a) for a in self.actions[-KEEP_RECENT_RUNS:]],
            warnings=[asdict(w) for w in self.warnings[-KEEP_RECENT_RUNS:]],
            errors=self.errors,
        )
        self._append_run_summary(summary)
        return summary

    def summarize_and_close_session(self, session_path: Path) -> bool:
        session_path = session_path.expanduser().resolve()
        if not session_path.exists():
            self._warn("warning", "session_missing", str(session_path), "session file not found during summarize")
            return False

        session_id = session_path.stem
        if self._is_session_summarized(session_id):
            trash_target = self._move_session_to_trash(session_path)
            removed = self._remove_session_metadata(session_id)
            self.actions.append(
                ActionRecord("close_summarized_session", str(session_path), f"db_exists -> {trash_target}; removed_metadata={removed}")
            )
            return True

        record = self._build_summary_record(session_path)
        inserted = self._insert_session_summary(record)
        if not inserted and not self._is_session_summarized(session_id):
            return False
        if inserted:
            self._mirror_session_summary_to_memory(record)

        trash_target = self._move_session_to_trash(session_path)
        removed = self._remove_session_metadata(session_id)
        self.actions.append(
            ActionRecord("summarize_and_close_session", str(session_path), f"sqlite -> {trash_target}; removed_metadata={removed}")
        )
        self.logger.info("summarized session %s and moved to %s", session_id, trash_target)
        return True

    def _summarize_done_sessions(self, session_paths: Dict[str, Path], session_map: Dict[str, Dict[str, Any]]) -> int:
        closed = 0
        for sid, path in sorted(session_paths.items()):
            meta = session_map.get(sid, {})
            if not self._should_summarize_done_session(path=path, meta=meta):
                continue
            try:
                if self.summarize_and_close_session(path):
                    closed += 1
            except Exception as exc:
                self._error(f"summarize done session failed: {path}: {exc}")
        return closed

    def _should_summarize_done_session(self, path: Path, meta: Dict[str, Any]) -> bool:
        if path.parent.name == ".trash":
            return False
        statuses = {str(item).strip().lower() for item in meta.get("statuses", []) if item not in (None, "")}
        if not statuses.intersection(DONE_STATUSES):
            return False
        if any(key == f"agent:{self.agent}:main" for key in meta.get("keys", [])):
            return False
        return True

    def _scan_session_inventory(self) -> Tuple[Dict[str, Path], Set[str]]:
        session_paths: Dict[str, Path] = {}
        archived_session_ids: Set[str] = set()
        try:
            for entry in os.scandir(self.sessions_dir):
                if not entry.is_file():
                    continue
                name = entry.name
                if name.endswith(".jsonl"):
                    session_paths[Path(name).stem] = Path(entry.path)
            if self.archive_dir.exists():
                for root, _, files in os.walk(self.archive_dir):
                    for name in files:
                        if name.endswith(".jsonl.gz"):
                            archived_session_ids.add(name[:-8])
        except FileNotFoundError:
            pass
        return session_paths, archived_session_ids

    def _purge_old_deleted_backups(self) -> int:
        removed = 0
        cutoff = time.time() - DELETE_AFTER_DAYS * 86400
        for path in sorted(self.sessions_dir.glob("*.deleted.*")):
            try:
                if path.stat().st_mtime > cutoff:
                    continue
                self._remove_file(path, f"older than {DELETE_AFTER_DAYS}d deleted backup")
                removed += 1
            except Exception as exc:
                self._error(f"purge deleted backup failed: {path}: {exc}")
        return removed

    def _archive_old_sessions(self, kind: str, session_paths: Dict[str, Path], session_map: Dict[str, Dict[str, Any]]) -> int:
        archived = 0
        cutoff_days = CRON_ARCHIVE_AFTER_DAYS if kind == "cron-run" else SUBAGENT_ARCHIVE_AFTER_DAYS
        cutoff = time.time() - cutoff_days * 86400
        for sid, path in sorted(session_paths.items()):
            classification = classify_session(path, session_map, agent=self.agent)
            if classification != kind:
                continue
            try:
                if path.stat().st_mtime > cutoff:
                    continue
                target_dir = self.cron_archive_dir if kind == "cron-run" else self.subagent_archive_dir
                self._archive_gzip(path, target_dir, classification)
                archived += 1
            except Exception as exc:
                self._error(f"archive {kind} failed: {path}: {exc}")
        return archived

    def _clean_sessions_metadata(self, active_session_ids: Set[str], archived_session_ids: Set[str]) -> int:
        if not self.sessions_json.exists():
            return 0
        data = self._load_sessions_json()
        to_remove: List[str] = []
        for key, value in data.items():
            session_id = value.get("sessionId") if isinstance(value, dict) else None
            if not session_id:
                self.actions.append(ActionRecord("remove_orphan_metadata", key, "missing sessionId"))
                to_remove.append(key)
                continue
            if session_id in active_session_ids or session_id in archived_session_ids:
                continue
            self.actions.append(ActionRecord("remove_orphan_metadata", key, f"sessionId={session_id}"))
            to_remove.append(key)
        if not to_remove:
            return 0
        if not self.dry_run:
            for key in to_remove:
                data.pop(key, None)
            self._write_sessions_json(data)
            self.logger.info("updated sessions.json incrementally: removed %s orphan entries", len(to_remove))
        return len(to_remove)

    def _purge_orphan_reset_files(self) -> int:
        removed = 0
        for path in sorted(self.sessions_dir.glob("*.reset.*")):
            match = RESET_RE.match(path.name)
            if not match:
                continue
            base_name = match.group("base")
            base_path = self.sessions_dir / base_name
            if base_path.exists():
                continue
            try:
                self._remove_file(path, "orphan reset backup")
                removed += 1
            except Exception as exc:
                self._error(f"remove reset backup failed: {path}: {exc}")
        return removed

    def _check_main_session_status(self, active_session_paths: Dict[str, Path], session_map: Dict[str, Dict[str, Any]]) -> None:
        if self.agent != "main":
            return
        main_id = self._main_session_id()
        path = active_session_paths.get(main_id, self.sessions_dir / f"{main_id}.jsonl")
        if not path.exists():
            self._warn("error", "main_session_missing", str(path), "main session transcript not found")
            return
        try:
            size = path.stat().st_size
            event_count = count_jsonl_lines(path)
            size_ratio = size / MAIN_SIZE_THRESHOLD
            event_ratio = event_count / MAIN_EVENT_THRESHOLD if MAIN_EVENT_THRESHOLD else 0
            if size_ratio >= WARN_RATIO or event_ratio >= WARN_RATIO:
                detail = (
                    f"session nearing compact threshold: events={event_count}/{MAIN_EVENT_THRESHOLD} ({event_ratio:.0%}), "
                    f"size={size}/{MAIN_SIZE_THRESHOLD} ({size_ratio:.0%})"
                )
                self._warn("warning", "main_session_near_threshold", str(path), detail)
            else:
                self.logger.info(
                    "main session healthy: events=%s/%s, size=%s/%s",
                    event_count,
                    MAIN_EVENT_THRESHOLD,
                    size,
                    MAIN_SIZE_THRESHOLD,
                )
        except Exception as exc:
            self._error(f"check main session status failed: {path}: {exc}")

    def _main_session_id(self) -> str:
        data = self._load_sessions_json()
        item = data.get(f"agent:{self.agent}:main", {})
        if isinstance(item, dict) and item.get("sessionId"):
            return str(item["sessionId"])
        return MAIN_SESSION_ID_FALLBACK

    def _load_sessions_json(self) -> Dict[str, Any]:
        if self._sessions_cache is not None:
            return self._sessions_cache
        if not self.sessions_json.exists():
            self._sessions_cache = {}
            return self._sessions_cache
        with self.sessions_json.open("r", encoding="utf-8") as fh:
            self._sessions_cache = json.load(fh)
        return self._sessions_cache

    def _write_sessions_json(self, data: Dict[str, Any]) -> None:
        tmp = self.sessions_json.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.sessions_json)
        self._sessions_cache = data

    def _build_session_index(self, sessions_json: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        idx: Dict[str, Dict[str, Any]] = {}
        for key, value in sessions_json.items():
            if not isinstance(value, dict):
                continue
            sid = value.get("sessionId")
            if not sid:
                continue
            idx.setdefault(sid, {"keys": [], "labels": [], "statuses": [], "entries": []})
            idx[sid]["keys"].append(key)
            label = value.get("label")
            if label:
                idx[sid]["labels"].append(label)
            status = value.get("status") or value.get("state")
            if status:
                idx[sid]["statuses"].append(status)
            idx[sid]["entries"].append({"key": key, "value": value})
        return idx

    def _session_entries_for_id(self, session_id: str) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        for key, value in self._load_sessions_json().items():
            if isinstance(value, dict) and str(value.get("sessionId") or "") == session_id:
                entries.append({"key": key, "value": value})
        return entries

    def _build_summary_record(self, session_path: Path) -> Dict[str, Any]:
        session_id = session_path.stem
        entries = self._session_entries_for_id(session_id)
        events = load_session_events(session_path)
        session_meta = build_session_metadata(
            agent=self.agent,
            session_id=session_id,
            session_path=session_path,
            entries=entries,
            events=events,
        )
        llm_result = self._llm_extract_session_summary(session_meta=session_meta, events=events)
        summary_text = clamp_text(str(llm_result.get("summary_text") or ""), 200)
        if not summary_text:
            raise RuntimeError(f"empty summary_text returned for {session_id}")
        runtime_minutes = safe_float(llm_result.get("runtime_minutes"), default=session_meta["runtime_minutes"])
        created_at = first_non_empty(str(llm_result.get("created_at") or "").strip(), str(session_meta["created_at"]))
        return {
            "session_id": session_id,
            "agent": self.agent,
            "task_label": first_non_empty(str(llm_result.get("task_label") or "").strip(), str(session_meta.get("task_label") or "")),
            "verdict": normalize_verdict(first_non_empty(str(llm_result.get("verdict") or ""), str(session_meta.get("verdict") or ""))),
            "runtime_minutes": round(max(runtime_minutes, 0.0), 2),
            "summary_text": summary_text,
            "code_changes": first_non_empty(str(llm_result.get("code_changes") or "").strip(), str(session_meta.get("code_changes") or "")),
            "created_at": created_at,
        }

    def _summary_config_or_raise(self) -> Dict[str, str]:
        if self._summary_config is None:
            self._summary_config = resolve_summary_config()
        return self._summary_config

    def _llm_extract_session_summary(self, session_meta: Dict[str, Any], events: List[Dict[str, Any]]) -> Dict[str, Any]:
        config = self._summary_config_or_raise()
        last_error: Optional[Exception] = None
        for limit in (4000, 8000, 16000, SUMMARY_TRANSCRIPT_LIMIT):
            transcript = render_session_transcript(events, limit=limit)
            prompt = build_summary_prompt(session_meta=session_meta, transcript=transcript)
            try:
                raw = call_bailian_summary_api(prompt=prompt, config=config)
                data = extract_json_object(raw)
                if not isinstance(data, dict):
                    raise RuntimeError(f"LLM did not return JSON object: {raw[:300]}")
                return data
            except Exception as exc:
                last_error = exc
                if limit == SUMMARY_TRANSCRIPT_LIMIT:
                    raise
        if last_error is not None:
            raise last_error
        raise RuntimeError('summary extraction failed unexpectedly')

    def _is_session_summarized(self, session_id: str) -> bool:
        SESSION_SUMMARY_DB.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(SESSION_SUMMARY_DB, timeout=SUMMARY_DB_TIMEOUT) as conn:
            ensure_sessions_summary_table(conn)
            row = conn.execute("SELECT 1 FROM sessions WHERE session_id = ? LIMIT 1", (session_id,)).fetchone()
            return row is not None

    def _insert_session_summary(self, record: Dict[str, Any]) -> bool:
        SESSION_SUMMARY_DB.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(SESSION_SUMMARY_DB, timeout=SUMMARY_DB_TIMEOUT) as conn:
            ensure_sessions_summary_table(conn)
            before = conn.total_changes
            conn.execute(
                """
                INSERT OR IGNORE INTO sessions (
                    session_id, agent, task_label, verdict, runtime_minutes, summary_text, code_changes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["session_id"],
                    record["agent"],
                    record["task_label"],
                    record["verdict"],
                    record["runtime_minutes"],
                    record["summary_text"],
                    record["code_changes"],
                    record["created_at"],
                ),
            )
            conn.commit()
            return conn.total_changes > before

    def _mirror_session_summary_to_memory(self, record: Dict[str, Any]) -> None:
        summary_text = str(record.get("summary_text") or "").strip()
        if len(summary_text) < 10:
            self.logger.info(
                "skip fusion_write for session %s: summary too short",
                record.get("session_id"),
            )
            return

        if fusion_write is None:
            self.logger.warning(
                "skip fusion_write for session %s: import unavailable (%s)",
                record.get("session_id"),
                FUSION_WRITE_IMPORT_ERROR,
            )
            return

        runtime_minutes = round(max(safe_float(record.get("runtime_minutes"), default=0.0), 0.0), 2)
        metadata = {
            "agent": str(record.get("agent") or self.agent),
            "task_label": str(record.get("task_label") or ""),
            "verdict": normalize_verdict(str(record.get("verdict") or "")),
            "runtime_minutes": runtime_minutes,
        }
        text = (
            f"[session-summary] agent={metadata['agent']}, "
            f"task={metadata['task_label']}, "
            f"verdict={metadata['verdict']}, "
            f"runtime={runtime_minutes}min, "
            f"summary={summary_text}, "
            f"code_changes={str(record.get('code_changes') or '')}"
        )

        try:
            result = fusion_write(
                text=text,
                source_memory_id=f"session-summary:{record['session_id']}",
                source_file="maintain_sessions.py",
                source_type="session_cleanup",
                user_id="shared",
            )
            if result.get("ok"):
                self.actions.append(
                    ActionRecord(
                        "mirror_session_summary_to_memory",
                        str(record.get("session_id") or ""),
                        f"source_memory_id=session-summary:{record['session_id']}",
                    )
                )
                return
            self.logger.warning(
                "fusion_write returned non-ok for session %s: %s",
                record.get("session_id"),
                result.get("error") or result.get("status") or "unknown error",
            )
        except Exception as exc:
            self.logger.warning("fusion_write failed for session %s: %s", record.get("session_id"), exc)

    def _move_session_to_trash(self, session_path: Path) -> Path:
        target = unique_trash_target(self.session_trash_dir, session_path.name)
        if self.dry_run:
            return target
        self.session_trash_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(session_path), str(target))
        return target

    def _remove_session_metadata(self, session_id: str) -> int:
        data = self._load_sessions_json()
        to_remove = [key for key, value in data.items() if isinstance(value, dict) and str(value.get("sessionId") or "") == session_id]
        if not to_remove:
            return 0
        if self.dry_run:
            return len(to_remove)
        for key in to_remove:
            data.pop(key, None)
        self._write_sessions_json(data)
        return len(to_remove)

    def _archive_gzip(self, source: Path, target_dir: Path, detail: str) -> None:
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{source.name}.gz"
        if self.dry_run:
            self.actions.append(ActionRecord("archive_gzip", str(source), f"{detail} -> {target}"))
            return
        with source.open("rb") as sfh, gzip.open(target, "wb") as zfh:
            shutil.copyfileobj(sfh, zfh)
        source.unlink()
        self.actions.append(ActionRecord("archive_gzip", str(source), f"{detail} -> {target}"))
        self.logger.info("archived %s to %s", source.name, target)

    def _remove_file(self, path: Path, detail: str) -> None:
        if not self.dry_run:
            path.unlink(missing_ok=True)
        self.actions.append(ActionRecord("remove_file", str(path), detail))
        self.logger.info("removed %s (%s)", path.name, detail)

    def _append_run_summary(self, summary: RunSummary) -> None:
        if self.dry_run:
            return
        with RUNS_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(summary), ensure_ascii=False) + "\n")

    def _append_warning_log(self, warning: WarningRecord) -> None:
        if self.dry_run:
            return
        with WARN_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"timestamp": utc_now(), **asdict(warning)}, ensure_ascii=False) + "\n")

    def _warn(self, level: str, kind: str, path: str, detail: str) -> None:
        warning = WarningRecord(level=level, kind=kind, path=path, detail=detail)
        self.warnings.append(warning)
        log_fn = self.logger.warning if level == "warning" else self.logger.error
        log_fn("%s: %s (%s)", kind, detail, path)
        self._append_warning_log(warning)

    def _notify(self, message: str) -> None:
        try:
            if sys.platform == "darwin":
                escaped = message.replace('"', '\\"')
                os.system(f"osascript -e 'display notification \"{escaped}\" with title \"Hermes\"'")
            elif sys.platform.startswith("linux"):
                if shutil.which("notify-send"):
                    os.system(f"notify-send 'Hermes' {shell_quote(message)}")
        except Exception as exc:
            self._error(f"notify failed: {exc}")

    def _error(self, message: str) -> None:
        self.errors.append(message)
        self.logger.error(message)


@contextmanager
def file_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w", encoding="utf-8") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise SystemExit("maintain_sessions is already running")
            raise
        fh.write(str(os.getpid()))
        fh.flush()
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def classify_session(path: Path, session_index: Dict[str, Dict[str, Any]], agent: str = "main") -> str:
    sid = path.stem
    meta = session_index.get(sid, {})
    keys = meta.get("keys", [])
    labels = meta.get("labels", [])

    if any(k == f"agent:{agent}:main" for k in keys):
        return "main"
    if any(":direct:" in k for k in keys):
        return "direct"
    if any(k.startswith(f"agent:{agent}:subagent:") for k in keys):
        return "subagent"
    if any(":cron:" in k and ":run:" in k for k in keys):
        return "cron-run"
    if any(k.startswith(f"agent:{agent}:cron:") for k in keys):
        return "cron"
    joined = " ".join(labels + keys + [path.name]).lower()
    if "subagent" in joined:
        return "subagent"
    if "cron:" in joined or "cron-" in joined or "heartbeat" in joined:
        return "cron-run"
    if agent == "main" and sid == MAIN_SESSION_ID_FALLBACK:
        return "main"
    if not UUID_RE.match(sid):
        if sid.startswith("cron-"):
            return "cron"
        return "direct"
    return "unknown"


def ensure_sessions_summary_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            agent TEXT,
            task_label TEXT,
            verdict TEXT,
            runtime_minutes REAL,
            summary_text TEXT,
            code_changes TEXT,
            created_at TEXT
        )
        """
    )


def resolve_summary_config() -> Dict[str, str]:
    file_values: Dict[str, str] = {}
    for env_path in SUMMARY_ENV_CANDIDATES:
        if env_path.exists():
            file_values.update(parse_dotenv_file(env_path))

    def pick(*keys: str) -> str:
        for key in keys:
            value = os.environ.get(key)
            if value:
                return value.strip()
        for key in keys:
            value = file_values.get(key)
            if value:
                return value.strip()
        return ""

    def pick_file_first(*keys: str) -> str:
        for key in keys:
            value = file_values.get(key)
            if value:
                return value.strip()
        for key in keys:
            value = os.environ.get(key)
            if value:
                return value.strip()
        return ""

    base_url = (
        pick_file_first("SESSION_SUMMARY_BASE_URL", "OLLAMA_BASE_URL", "DASHSCOPE_BASE_URL", "BAILIAN_BASE_URL", "OPENAI_BASE_URL")
        or SUMMARY_DEFAULT_OFFICIAL_BASE_URL
    )
    api_key = pick_file_first("SESSION_SUMMARY_API_KEY", "OLLAMA_API_KEY", "DASHSCOPE_API_KEY", "BAILIAN_API_KEY")
    requested_model = (
        pick_file_first("SESSION_SUMMARY_MODEL", "OLLAMA_MODEL", "DASHSCOPE_MODEL", "BAILIAN_MODEL", "OPENAI_MODEL")
        or default_summary_model(base_url)
    )

    if is_ollama_base_url(base_url):
        resolved_model, ollama_detail = resolve_ollama_summary_model(base_url=base_url, requested_model=requested_model)
        if resolved_model:
            return {"api_key": api_key, "base_url": base_url.rstrip("/"), "model": resolved_model}

        fallback_base_url = pick_file_first("OPENAI_BASE_URL")
        fallback_api_key = pick_file_first("OPENAI_API_KEY")
        fallback_model = pick_file_first("OPENAI_MODEL") or SUMMARY_DEFAULT_OPENAI_COMPAT_MODEL
        if fallback_base_url and fallback_api_key:
            return {
                "api_key": fallback_api_key,
                "base_url": fallback_base_url.rstrip("/"),
                "model": fallback_model,
            }

        requested_label = requested_model or SUMMARY_DEFAULT_OLLAMA_MODEL
        raise RuntimeError(
            f"summary model '{requested_label}' is unavailable on Ollama at {base_url}. {ollama_detail} "
            "Configure SESSION_SUMMARY_MODEL to an installed chat model or set OPENAI_BASE_URL / OPENAI_API_KEY for fallback."
        )

    if not api_key:
        api_key = pick_file_first("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "missing summary API key; expected SESSION_SUMMARY_API_KEY / OPENAI_API_KEY / DASHSCOPE_API_KEY / BAILIAN_API_KEY in env or one of "
            + ", ".join(str(p) for p in SUMMARY_ENV_CANDIDATES)
        )
    return {"api_key": api_key, "base_url": base_url.rstrip("/"), "model": requested_model}


def default_summary_model(base_url: str) -> str:
    if is_ollama_base_url(base_url):
        return SUMMARY_DEFAULT_OLLAMA_MODEL
    return SUMMARY_DEFAULT_OPENAI_MODEL if "coding.dashscope.aliyuncs.com" in base_url.lower() else SUMMARY_DEFAULT_OFFICIAL_MODEL


def is_ollama_base_url(base_url: str) -> bool:
    raw = (base_url or "").strip()
    if not raw:
        return False
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "0.0.0.0"} and (parsed.port in {None, 11434})


def resolve_ollama_summary_model(base_url: str, requested_model: str) -> Tuple[Optional[str], str]:
    try:
        models = fetch_ollama_models(base_url)
    except Exception as exc:
        return None, f"Failed to inspect local Ollama models: {exc}"

    if not models:
        return None, "Ollama returned no installed models."

    installed_names = [str(item.get("name") or item.get("model") or "").strip() for item in models]
    installed_names = [name for name in installed_names if name]
    requested = (requested_model or "").strip()

    if requested:
        for item in models:
            name = str(item.get("name") or item.get("model") or "").strip()
            if not name or not ollama_model_matches(name, requested):
                continue
            if is_ollama_embedding_model(item):
                return None, f"Installed model '{name}' is embedding-only."
            return name, f"Using installed model '{name}'."

    for item in models:
        name = str(item.get("name") or item.get("model") or "").strip()
        if not name or is_ollama_embedding_model(item):
            continue
        return name, f"Configured model '{requested or SUMMARY_DEFAULT_OLLAMA_MODEL}' was unavailable; using installed chat model '{name}'."

    if installed_names:
        return None, f"Installed models are not chat-capable: {', '.join(installed_names)}."
    return None, "Ollama returned no model names."


def fetch_ollama_models(base_url: str) -> List[Dict[str, Any]]:
    url = f"{base_url.rstrip('/')}/api/tags"
    req = urllib.request.Request(url, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=SUMMARY_CONNECTIVITY_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} calling {url}: {body[:400]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"URL error calling {url}: {exc}") from exc

    data = json.loads(raw)
    models = data.get("models")
    return models if isinstance(models, list) else []


def ollama_model_matches(installed_name: str, requested_model: str) -> bool:
    installed = (installed_name or "").strip().lower()
    requested = (requested_model or "").strip().lower()
    if not installed or not requested:
        return False
    aliases = {requested}
    if requested.endswith(":latest"):
        aliases.add(requested[: -len(":latest")])
    else:
        aliases.add(f"{requested}:latest")
    return installed in aliases


def is_ollama_embedding_model(model_info: Dict[str, Any]) -> bool:
    details = model_info.get("details") if isinstance(model_info, dict) else None
    if not isinstance(details, dict):
        return False

    families: Set[str] = set()
    family = details.get("family")
    if isinstance(family, str) and family.strip():
        families.add(family.strip().lower())
    raw_families = details.get("families")
    if isinstance(raw_families, list):
        for item in raw_families:
            if isinstance(item, str) and item.strip():
                families.add(item.strip().lower())
    return bool(families.intersection(OLLAMA_EMBEDDING_FAMILIES))


def parse_dotenv_file(path: Path) -> Dict[str, str]:
    data: Dict[str, str] = {}
    try:
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                data[key] = value
    except FileNotFoundError:
        pass
    return data


def post_json(url: str, headers: Dict[str, str], payload: Dict[str, Any]) -> str:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
    )
    try:
        with urllib.request.urlopen(req, timeout=SUMMARY_CONNECTIVITY_TIMEOUT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} calling {url}: {body[:800]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"URL error calling {url}: {exc}") from exc


def call_bailian_summary_api(prompt: str, config: Dict[str, str]) -> str:
    base_url = config["base_url"].rstrip("/")
    api_key = config["api_key"]
    model = config["model"]

    if is_ollama_base_url(base_url):
        return call_ollama_summary_api(prompt=prompt, config=config)

    if base_url.endswith("/api/v1") and "dashscope.aliyuncs.com" in base_url:
        url = f"{base_url}/services/aigc/text-generation/generation"
        payload = {
            "model": model,
            "input": {"prompt": prompt},
            "parameters": {"max_tokens": 700, "temperature": 0.1, "result_format": "message"},
        }
        raw = post_json(url=url, headers={"Authorization": f"Bearer {api_key}"}, payload=payload)
        data = json.loads(raw)
        output = data.get("output") or {}
        if isinstance(output.get("text"), str) and output.get("text").strip():
            return output["text"]
        for choice in output.get("choices") or []:
            message = choice.get("message") or {}
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content
            if isinstance(content, list):
                parts = [str(item.get("text") or "").strip() for item in content if isinstance(item, dict)]
                merged = "\n".join(part for part in parts if part)
                if merged:
                    return merged
        raise RuntimeError(f"DashScope generation returned no text: {raw[:400]}")

    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你是严谨的 session 摘要器。必须只输出 JSON，不要 Markdown，不要解释。"},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 700,
        "temperature": 0.1,
    }
    raw = post_json(url=url, headers={"Authorization": f"Bearer {api_key}"}, payload=payload)
    data = json.loads(raw)
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"chat completions returned no choices: {raw[:400]}")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [str(item.get("text") or "").strip() for item in content if isinstance(item, dict)]
        return "\n".join(part for part in parts if part)
    raise RuntimeError(f"chat completions returned no content: {raw[:400]}")


def call_ollama_summary_api(prompt: str, config: Dict[str, str]) -> str:
    base_url = config["base_url"].rstrip("/")
    model = config["model"]
    if base_url.endswith("/v1"):
        url = f"{base_url}/chat/completions"
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": "你是严谨的 session 摘要器。必须只输出 JSON，不要 Markdown，不要解释。"},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 700,
            "temperature": 0.1,
        }
        raw = post_json(url=url, headers={}, payload=payload)
        data = json.loads(raw)
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"ollama v1 chat completions returned no choices: {raw[:400]}")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, str):
            return content
        raise RuntimeError(f"ollama v1 chat completions returned no content: {raw[:400]}")

    url = f"{base_url}/api/chat"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你是严谨的 session 摘要器。必须只输出 JSON，不要 Markdown，不要解释。"},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "options": {
            "temperature": 0.1,
            "num_predict": 700,
        },
    }
    raw = post_json(url=url, headers={}, payload=payload)
    data = json.loads(raw)
    message = data.get("message") or {}
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content
    raise RuntimeError(f"ollama chat returned no content: {raw[:400]}")


def load_session_events(path: Path) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                events.append(item)
    return events


def extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            if not isinstance(item, dict):
                continue
            for key in ("text", "input", "output", "content"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
                    break
        return "\n".join(parts).strip()
    return ""


def render_session_transcript(events: List[Dict[str, Any]], limit: int = SUMMARY_TRANSCRIPT_LIMIT) -> str:
    chunks: List[str] = []
    for event in events:
        if event.get("type") != "message":
            continue
        message = event.get("message") or {}
        role = str(message.get("role") or "unknown")
        tool_name = str(message.get("toolName") or "").strip()
        text = trim_multiline(extract_message_text(message.get("content")), SUMMARY_LINE_LIMIT)
        if not text:
            continue
        prefix = f"[{event.get('timestamp')}] {role}"
        if tool_name:
            prefix += f"/{tool_name}"
        chunks.append(f"{prefix}: {text}")
    return head_tail_text("\n\n".join(chunks), limit=limit)


def infer_task_label_from_events(events: List[Dict[str, Any]]) -> str:
    for event in events:
        if event.get("type") != "message":
            continue
        message = event.get("message") or {}
        if message.get("role") != "user":
            continue
        text = extract_message_text(message.get("content"))
        if not text:
            continue
        match = TASK_ID_RE.search(text)
        if match:
            return match.group(0).lstrip("#")
        label_match = re.search(r"(?:Label|标签|任务编号)\s*[:：]\s*([^\n]+)", text, re.I)
        if label_match:
            return label_match.group(1).strip()
    return ""


def infer_verdict_from_text(text: str) -> str:
    matches = list(VERDICT_RE.finditer((text or "").lower()))
    if not matches:
        return "unknown"
    return normalize_verdict(matches[-1].group(1))


def infer_code_changes(text: str) -> str:
    seen: Set[str] = set()
    paths: List[str] = []
    for match in CODE_PATH_RE.finditer(text or ""):
        candidate = match.group(0).strip().strip("`'")
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        paths.append(candidate)
        if len(paths) >= 6:
            break
    return "; ".join(paths)


def build_session_metadata(
    agent: str,
    session_id: str,
    session_path: Path,
    entries: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
) -> Dict[str, Any]:
    entry_values = [item["value"] for item in entries if isinstance(item.get("value"), dict)]
    created_candidates = [normalize_timestamp(str(value.get("createdAt") or ""), from_millis=True) for value in entry_values]
    event_first_ts = normalize_timestamp(str(events[0].get("timestamp") or "")) if events else ""
    created_at = first_non_empty(*created_candidates, event_first_ts, datetime.fromtimestamp(session_path.stat().st_mtime, tz=timezone.utc).isoformat())

    ended_candidates = [normalize_timestamp(str(value.get("endedAt") or ""), from_millis=True) for value in entry_values]
    updated_candidates = [normalize_timestamp(str(value.get("updatedAt") or ""), from_millis=True) for value in entry_values]
    event_last_ts = normalize_timestamp(str(events[-1].get("timestamp") or "")) if events else ""
    finished_at = first_non_empty(*ended_candidates, *updated_candidates, event_last_ts, created_at)

    labels = [str(value.get("label") or "").strip() for value in entry_values if str(value.get("label") or "").strip()]
    transcript = render_session_transcript(events, limit=8000)

    return {
        "session_id": session_id,
        "agent": agent,
        "task_label": first_non_empty(*labels, infer_task_label_from_events(events)),
        "verdict": infer_verdict_from_text(transcript),
        "runtime_minutes": compute_runtime_minutes(created_at, finished_at),
        "created_at": created_at,
        "session_path": str(session_path),
        "code_changes": infer_code_changes(transcript),
        "keys": [str(item.get("key") or "") for item in entries],
        "statuses": [str(value.get("status") or value.get("state") or "") for value in entry_values],
    }


def build_summary_prompt(session_meta: Dict[str, Any], transcript: str) -> str:
    meta = {
        "session_id": session_meta.get("session_id"),
        "agent": session_meta.get("agent"),
        "task_label": session_meta.get("task_label"),
        "verdict_hint": session_meta.get("verdict"),
        "runtime_minutes": session_meta.get("runtime_minutes"),
        "created_at": session_meta.get("created_at"),
        "code_changes_hint": session_meta.get("code_changes"),
        "statuses": session_meta.get("statuses"),
    }
    schema = {
        "summary_text": "中文，200字内，可读摘要",
    }
    return (
        "请从下面的 Hermes session transcript 中提炼简洁摘要。"
        "必须只返回 JSON 对象，字段严格限定为 summary_text。"
        "summary_text 必须是中文、200字内、可读，直接概括任务、结果和关键产出，不要重复元数据，不要输出 Markdown，不要解释。\n\n"
        f"可用元数据：\n{json.dumps(meta, ensure_ascii=False, indent=2)}\n\n"
        f"目标 JSON schema：\n{json.dumps(schema, ensure_ascii=False, indent=2)}\n\n"
        f"session transcript：\n{transcript}"
    )


def extract_json_object(text: str) -> Dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        data = json.loads(raw[start : end + 1])
        if isinstance(data, dict):
            return data
    raise RuntimeError(f"unable to parse JSON object from model output: {raw[:400]}")


def unique_trash_target(trash_dir: Path, filename: str) -> Path:
    trash_dir.mkdir(parents=True, exist_ok=True)
    target = trash_dir / filename
    if not target.exists():
        return target
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = Path(filename).stem
    suffix = Path(filename).suffix
    return trash_dir / f"{base}.{stamp}{suffix}"


def normalize_verdict(value: str) -> str:
    lowered = (value or "").strip().lower()
    if lowered in {"pass", "fail", "block", "pass-with-note", "pass-with-risk", "unknown"}:
        return lowered
    match = VERDICT_RE.search(lowered)
    if match:
        return match.group(1).lower()
    return "unknown"


def normalize_timestamp(value: str, from_millis: bool = False) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    try:
        if from_millis or raw.isdigit():
            ts = float(raw)
            if ts > 1_000_000_000_000:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except Exception:
        return raw


def compute_runtime_minutes(start_iso: str, end_iso: str) -> float:
    try:
        start_dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(end_iso.replace("Z", "+00:00"))
        return round(max((end_dt - start_dt).total_seconds(), 0.0) / 60.0, 2)
    except Exception:
        return 0.0


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def trim_multiline(text: str, limit: int) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(limit - 1, 1)] + "…"


def clamp_text(text: str, limit: int) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(limit - 1, 1)] + "…"


def head_tail_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = max(limit // 3, 1)
    tail = max(limit - head - 24, 1)
    return text[:head] + "\n\n...[middle omitted]...\n\n" + text[-tail:]


def first_non_empty(*values: Any) -> str:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def ensure_dirs(paths: Optional[Iterable[Path]] = None) -> None:
    if paths is None:
        paths = [DELETED_ARCHIVE_DIR, CRON_ARCHIVE_DIR, SUBAGENT_ARCHIVE_DIR, SESSIONS_DIR / ".trash", LOG_DIR, LOCK_FILE.parent]
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def shell_quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def count_jsonl_lines(path: Path) -> int:
    count = 0
    with path.open("rb") as fh:
        for line in fh:
            if line.strip():
                count += 1
    return count


def main(argv: List[str]) -> int:
    dry_run = "--dry-run" in argv
    with file_lock(LOCK_FILE):
        summaries: Dict[str, Any] = {}
        exit_code = 0
        for agent in AGENTS:
            maintainer = SessionMaintainer(dry_run=dry_run, agent=agent)
            summary = maintainer.run()
            summaries[agent] = asdict(summary)
            if summary.errors:
                exit_code = 1
    print(json.dumps(summaries, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
