#!/usr/bin/env python3
from __future__ import annotations

import sys
import argparse
import gzip
import os
import re
import shutil
import sqlite3
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import List

LOG_DIR_LOCAL = Path("/tmp/cron_logs")
LOG_DIR_LOCAL.mkdir(parents=True, exist_ok=True)
_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
_LOG_FILE = LOG_DIR_LOCAL / f"housekeep_hermes_{_stamp}.log"


def write_log(content: str) -> None:
    with open(_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(content + "\n")

HOME = Path.home()
HERMES_HOME = HOME / ".hermes"
LOG_DIR = HERMES_HOME / "logs"
LOG_ARCHIVE_DIR = LOG_DIR / "archive"
# gbrain autopilot 日志（launchd 直接 redirect，无自带轮转）。
GBRAIN_LOG_DIR = HOME / ".gbrain"
GBRAIN_AUTOPILOT_LOGS = ["autopilot.log", "autopilot.err"]
BACKUP_ROOT = HERMES_HOME / "backup" / "daily-hermes"
HERMES_TMP_BAILIAN_HOME = HERMES_HOME / "tmp" / "bailian_summarize_home"
HERMES_TMP_OCR_CHUNKS = HERMES_HOME / "tmp_ocr_chunks"
HERMES_CHROME_PROFILE = HERMES_HOME / "browser_profiles" / "zsxq_forward"
AGENTS_BASE = HERMES_HOME / "agents"
DELIVERY_QUEUE_DIR = HERMES_HOME / "delivery-queue"
SKILL_WORKSHOP_DIR = HERMES_HOME / "skill-workshop"

LOG_ROTATE_BYTES = 10 * 1024 * 1024
LOG_KEEP_ARCHIVES_PER_FILE = 7
LOG_KEEP_DAYS = 14
BACKUP_KEEP_DAYS = 7
DELIVERY_FAILED_KEEP_DAYS = 7
SKILL_TRAJECTORY_KEEP_DAYS = 30
SESSION_WARN_PER_AGENT = 50
SESSION_CRITICAL_PER_AGENT = 100
DB_WAL_SIZE_WARN_MB = 5

PYTHON_CACHE_DIR_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
HERMES_CACHE_DIRS = (
    HERMES_TMP_BAILIAN_HOME / ".cache",
    HERMES_TMP_BAILIAN_HOME / ".local",
    HERMES_TMP_BAILIAN_HOME / ".summarize",
    HERMES_TMP_OCR_CHUNKS,
)
CHROME_CACHE_DIRS = (
    HERMES_CHROME_PROFILE / "BrowserMetrics",
    HERMES_CHROME_PROFILE / "GrShaderCache",
    HERMES_CHROME_PROFILE / "GraphiteDawnCache",
    HERMES_CHROME_PROFILE / "ShaderCache",
    HERMES_CHROME_PROFILE / "component_crx_cache",
    HERMES_CHROME_PROFILE / "extensions_crx_cache",
    HERMES_CHROME_PROFILE / "Default" / "Cache",
    HERMES_CHROME_PROFILE / "Default" / "Code Cache",
    HERMES_CHROME_PROFILE / "Default" / "GPUCache",
    HERMES_CHROME_PROFILE / "Default" / "DawnGraphiteCache",
    HERMES_CHROME_PROFILE / "Default" / "DawnWebGPUCache",
)

DB_PATHS = [
    HERMES_HOME / "flows" / "registry.sqlite",
    HERMES_HOME / "tasks" / "runs.sqlite",
    HERMES_HOME / "sessions_summary.db",
    HERMES_HOME / "history.db",
    # state.db is the main session store (can grow to 1GB+); without WAL
    # checkpoint + optimize here it bloats unbounded.
    HERMES_HOME / "state.db",
]

LOG_ARCHIVE_RE = re.compile(r"^(?P<base>.+)\.(?P<ts>\d{8}_\d{6})\.gz$")
BACKUP_DIR_RE = re.compile(r"^(?P<day>\d{8})_(?P<time>\d{6})$")


@dataclass
class Action:
    kind: str
    path: str
    detail: str = ""


class Housekeeper:
    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self.actions: List[Action] = []
        self.trash_bin = shutil.which("trash")
        self.warnings: List[str] = []

    def run(self) -> None:
        self.checkpoint_wal()
        self.optimize_databases()
        self.rotate_logs()
        self.rotate_gbrain_logs()
        self.prune_log_archives()
        self.prune_backup_dirs()
        self.prune_workspace_caches()
        self.prune_delivery_queue()
        self.prune_skill_trajectories()
        self.prune_bak_files()
        self.check_session_counts()
        self.check_disk_usage()
        self.check_memory_dbs()
        self.print_summary()

    # ── WAL checkpoint ────────────────────────────────────
    def checkpoint_wal(self) -> None:
        for db_path in DB_PATHS:
            if not db_path.exists():
                continue
            wal_path = Path(str(db_path) + "-wal")
            if not wal_path.exists():
                continue
            try:
                wal_size_mb = wal_path.stat().st_size / (1024 * 1024)
            except FileNotFoundError:
                continue
            if wal_size_mb < 1:
                continue
            self.actions.append(Action("wal_checkpoint", str(db_path),
                                       f"WAL={wal_size_mb:.1f}MB"))
            if self.dry_run:
                continue
            try:
                conn = sqlite3.connect(str(db_path))
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.close()
            except Exception as exc:
                self.warnings.append(f"WAL checkpoint failed {db_path.name}: {exc}")

    # ── Database optimize ─────────────────────────────────
    def optimize_databases(self) -> None:
        for db_path in DB_PATHS:
            if not db_path.exists():
                continue
            self.actions.append(Action("db_optimize", str(db_path)))
            if self.dry_run:
                continue
            try:
                conn = sqlite3.connect(str(db_path))
                conn.execute("PRAGMA optimize")
                conn.close()
            except Exception as exc:
                self.warnings.append(f"DB optimize failed {db_path.name}: {exc}")

    # ── Log rotation ──────────────────────────────────────
    def rotate_logs(self) -> None:
        LOG_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        if not LOG_DIR.exists():
            return
        # 递归遍历 logs/ 下所有子目录（llama/ gbrain/ system_crontab/ 等），
        # 否则子目录里的日志（如 embedding-gte-qwen2-1.5b.log）永远不会被轮转，
        # 可长跑到数 GB（2026-06-18 实测 8.5GB）。
        for path in sorted(LOG_DIR.rglob("*")):
            if not path.is_file():
                continue
            if LOG_ARCHIVE_DIR in path.parents or path.parent == LOG_ARCHIVE_DIR:
                continue
            if path.name.startswith("."):
                continue
            if path.suffix not in {".log", ".jsonl"}:
                continue
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                continue
            if size < LOG_ROTATE_BYTES:
                continue
            self._rotate_log_copytruncate(path)

    def _rotate_log_copytruncate(self, path: Path) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        # 归档保留相对 logs/ 的子目录结构，避免不同子目录同名 log 互相覆盖。
        rel = path.relative_to(LOG_DIR)
        archive = LOG_ARCHIVE_DIR / rel.parent / f"{rel.name}.{ts}.gz"
        archive.parent.mkdir(parents=True, exist_ok=True)
        self.actions.append(Action("rotate_log", str(path), f"-> {archive.relative_to(LOG_ARCHIVE_DIR)}"))
        if self.dry_run:
            return
        with path.open("rb") as src, gzip.open(archive, "wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        with path.open("r+b") as fh:
            fh.truncate(0)

    def rotate_gbrain_logs(self) -> None:
        """Rotate ~/.gbrain/autopilot.{log,err} — launchd redirects stdout/
        stderr to these files in append mode with no built-in rotation, so
        they grow unbounded. Uses the same copytruncate + gzip archive
        strategy, archiving under ~/.hermes/logs/archive/gbrain/ so
        prune_log_archives cleans them uniformly."""
        if not GBRAIN_LOG_DIR.exists():
            return
        LOG_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        for name in GBRAIN_AUTOPILOT_LOGS:
            path = GBRAIN_LOG_DIR / name
            if not path.exists():
                continue
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                continue
            if size < LOG_ROTATE_BYTES:
                continue
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            archive = LOG_ARCHIVE_DIR / "gbrain" / f"{name}.{ts}.gz"
            archive.parent.mkdir(parents=True, exist_ok=True)
            self.actions.append(Action("rotate_log", str(path),
                                       f"-> {archive.relative_to(LOG_ARCHIVE_DIR)}"))
            if self.dry_run:
                continue
            with path.open("rb") as src, gzip.open(archive, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            with path.open("r+b") as fh:
                fh.truncate(0)

    # ── Log archive pruning ───────────────────────────────
    def prune_log_archives(self) -> None:
        if not LOG_ARCHIVE_DIR.exists():
            return
        grouped: dict[str, list[tuple[Path, datetime]]] = defaultdict(list)
        # 递归遍历归档目录（rotate_logs 现在按子目录结构归档）。
        for path in sorted(LOG_ARCHIVE_DIR.rglob("*")):
            if not path.is_file():
                continue
            match = LOG_ARCHIVE_RE.match(path.name)
            if not match:
                continue
            ts = datetime.strptime(match.group("ts"), "%Y%m%d_%H%M%S")
            # 分组 key 用相对归档目录的路径（含子目录），避免不同子目录
            # 下的同名 log（如 llama/embedding.log 与 gbrain/embedding.log）
            # 被错误地合并成一组。
            base_key = str(path.relative_to(LOG_ARCHIVE_DIR).parent / match.group("base"))
            grouped[base_key].append((path, ts))

        now = datetime.now()
        for base, items in grouped.items():
            items.sort(key=lambda x: x[1], reverse=True)
            for idx, (path, ts) in enumerate(items):
                age_days = (now - ts).days
                if idx < LOG_KEEP_ARCHIVES_PER_FILE and age_days <= LOG_KEEP_DAYS:
                    continue
                self._trash(path, f"log archive prune base={base} age={age_days}d idx={idx}")

    # ── Backup pruning ────────────────────────────────────
    def prune_backup_dirs(self) -> None:
        if not BACKUP_ROOT.exists():
            return
        grouped: dict[str, list[tuple[Path, datetime, bool]]] = defaultdict(list)
        for path in sorted(BACKUP_ROOT.iterdir()):
            if not path.is_dir():
                continue
            match = BACKUP_DIR_RE.match(path.name)
            if not match:
                continue
            ts = datetime.strptime(path.name, "%Y%m%d_%H%M%S")
            grouped[match.group("day")].append((path, ts, self._is_successful_backup(path)))

        kept_days = sorted(grouped.keys(), reverse=True)[:BACKUP_KEEP_DAYS]
        for day, items in grouped.items():
            items.sort(key=lambda x: x[1], reverse=True)
            keep_path = self._pick_backup_to_keep(items)
            for path, ts, ok in items:
                if day not in kept_days:
                    self._trash(path, f"backup expired day={day}")
                    continue
                if path == keep_path:
                    continue
                reason = "duplicate successful backup" if ok else "duplicate/incomplete backup"
                self._trash(path, f"{reason} day={day}")

    # ── Hermes caches ─────────────────────────────────────
    def prune_workspace_caches(self) -> None:
        self.prune_python_caches()
        for path in HERMES_CACHE_DIRS:
            self._remove_tree(path, "hermes cache")
        for path in CHROME_CACHE_DIRS:
            self._remove_tree(path, "chrome cache")

    def prune_python_caches(self) -> None:
        seen: set[Path] = set()
        for name in PYTHON_CACHE_DIR_NAMES:
            for path in HERMES_HOME.rglob(name):
                if not path.is_dir():
                    continue
                resolved = path.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                self._remove_tree(path, "python cache")

    # ── Delivery queue cleanup ────────────────────────────
    def prune_delivery_queue(self) -> None:
        if not DELIVERY_QUEUE_DIR.exists():
            return
        cutoff = datetime.now() - timedelta(days=DELIVERY_FAILED_KEEP_DAYS)
        for path in sorted(DELIVERY_QUEUE_DIR.iterdir()):
            if not path.is_dir():
                continue
            try:
                mtime = datetime.fromtimestamp(path.stat().st_mtime)
            except FileNotFoundError:
                continue
            if mtime < cutoff:
                self._trash(path, f"delivery failed expired ({mtime.strftime('%Y-%m-%d')})")

    # ── Skill trajectory cleanup ──────────────────────────
    def prune_skill_trajectories(self) -> None:
        if not SKILL_WORKSHOP_DIR.exists():
            return
        cutoff = datetime.now() - timedelta(days=SKILL_TRAJECTORY_KEEP_DAYS)
        count = 0
        for path in sorted(SKILL_WORKSHOP_DIR.iterdir()):
            if not path.is_file():
                continue
            if not path.suffix in {".json", ".jsonl"}:
                continue
            if "trajectory" not in path.name.lower():
                continue
            try:
                mtime = datetime.fromtimestamp(path.stat().st_mtime)
            except FileNotFoundError:
                continue
            if mtime < cutoff:
                self._trash(path, f"skill trajectory expired ({mtime.strftime('%Y-%m-%d')})")
                count += 1
                if count >= 100:
                    self.actions.append(Action("trash_limit", str(SKILL_WORKSHOP_DIR),
                                               f"reached limit of 100, more remaining"))
                    break

    # ── .bak file cleanup ─────────────────────────────────
    def prune_bak_files(self) -> None:
        bak_files = list(HERMES_HOME.rglob("*.bak*"))
        bak_files = [p for p in bak_files
                     if ".git" not in p.parts
                     and "node_modules" not in p.parts
                     and ".venv" not in p.parts
                     and "venv" not in p.parts]
        for path in bak_files:
            self._trash(path, ".bak file")

    # ── Session count monitoring ──────────────────────────
    def check_session_counts(self) -> None:
        if not AGENTS_BASE.exists():
            return
        for agent_dir in sorted(AGENTS_BASE.iterdir()):
            if not agent_dir.is_dir():
                continue
            sessions_dir = agent_dir / "sessions"
            if not sessions_dir.exists():
                continue
            try:
                count = sum(1 for _ in sessions_dir.iterdir())
            except Exception:
                continue
            agent_name = agent_dir.name
            if count >= SESSION_CRITICAL_PER_AGENT:
                self.warnings.append(
                    f"CRITICAL: {agent_name} has {count} session files "
                    f"(limit={SESSION_CRITICAL_PER_AGENT})"
                )
            elif count >= SESSION_WARN_PER_AGENT:
                self.warnings.append(
                    f"WARNING: {agent_name} has {count} session files "
                    f"(warn={SESSION_WARN_PER_AGENT})"
                )

    # ── Disk usage ─────────────────────────────────────────
    def check_disk_usage(self) -> None:
        try:
            total = sum(
                f.stat().st_size for f in HERMES_HOME.rglob("*")
                if f.is_file() and ".git" not in f.parts
            )
            total_mb = total / (1024 * 1024)
        except Exception:
            return
        if total_mb > 10000:
            self.warnings.append(
                f"Disk: .hermes total {total_mb:.0f}MB (>10GB)"
            )
        self.actions.append(Action("disk_usage", str(HERMES_HOME),
                                   f"total={total_mb:.0f}MB"))

    # ── Memory DB sizes ───────────────────────────────────
    def check_memory_dbs(self) -> None:
        memory_dir = HERMES_HOME / "memory"
        if not memory_dir.exists():
            return
        for path in sorted(memory_dir.iterdir()):
            if path.suffix != ".sqlite":
                continue
            try:
                size_mb = path.stat().st_size / (1024 * 1024)
            except FileNotFoundError:
                continue
            if size_mb > 50:
                self.warnings.append(
                    f"Memory DB large: {path.name} = {size_mb:.0f}MB"
                )

    # ── Helpers ────────────────────────────────────────────
    def _remove_tree(self, path: Path, detail: str) -> None:
        if not path.exists():
            return
        self.actions.append(Action("remove_tree", str(path), detail))
        if self.dry_run:
            return
        if path.is_symlink() or path.is_file():
            path.unlink()
            return
        shutil.rmtree(path)

    def _pick_backup_to_keep(self, items: list[tuple[Path, datetime, bool]]) -> Path:
        for path, _, ok in items:
            if ok:
                return path
        return items[0][0]

    def _is_successful_backup(self, path: Path) -> bool:
        required = [
            path / "manifest.txt",
            path / "hermes-config.tar.gz",
            path / "hermes-memory.tar.gz",
            path / "dxwx_pgdump.sql.gz",
        ]
        for item in required:
            if not item.exists():
                return False
            try:
                if item.stat().st_size <= 0:
                    return False
            except FileNotFoundError:
                return False
        return True

    def _trash(self, path: Path, detail: str) -> None:
        self.actions.append(Action("trash", str(path), detail))
        if self.dry_run:
            return
        if self.trash_bin:
            subprocess.run([self.trash_bin, str(path)], check=True)
        else:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()

    # ── Summary ────────────────────────────────────────────
    def print_summary(self) -> None:
        by_kind: dict[str, int] = defaultdict(int)
        for action in self.actions:
            by_kind[action.kind] += 1
        lines = ["=== Hermes housekeeping summary ==="]
        for kind in sorted(by_kind):
            lines.append(f"  {kind}: {by_kind[kind]}")

        if self.warnings:
            lines.append(f"\n  Warnings ({len(self.warnings)}):")
            for w in self.warnings:
                lines.append(f"  - {w}")

        if not self.actions:
            lines.append("  (no changes)")

        if self.actions and not self.dry_run:
            lines.append(f"\n  Total actions: {len(self.actions)}")

        for line in lines:
            write_log(line)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Hermes housekeeping: rotate logs, prune backups, "
                    "checkpoint WAL, optimize DBs, monitor sessions."
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="Show planned actions only")
    parser.add_argument("--no-trash", action="store_true",
                        help="Use rm/rmtree instead of trash command")
    parser.add_argument("--no-delete", action="store_true",
                        help="Skip destructive actions (trash/remove), report only")
    args = parser.parse_args()

    try:
        hk = Housekeeper(dry_run=args.dry_run)
        if args.no_trash:
            hk.trash_bin = None
        if args.no_delete:
            hk.dry_run = True
        hk.run()
        return 0
    except Exception as exc:
        print(f"【ERROR】housekeep_hermes: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
