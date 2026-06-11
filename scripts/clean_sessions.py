#!/usr/bin/env python3
"""
清理历史 session 文件
- 删除各 agent sessions 目录下超过保留期的 .jsonl 文件
- 同时清理严格匹配的 .jsonl.deleted.* 残留文件
- 支持 dry-run、按最近文件数保留、按总大小上限保留
"""
from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

RETAIN_DAYS = 0
MAX_DELETE_PER_AGENT = 200
AGENTS_BASE = Path.home() / ".hermes" / "agents"
LOG_FILE = Path.home() / ".hermes" / "logs" / "session_cleanup.log"
DELETED_RE = re.compile(r".+\.jsonl\.deleted\..+")


@dataclass(frozen=True)
class SessionFile:
    path: Path
    name: str
    mtime: float
    size: int


@dataclass(frozen=True)
class DeleteCandidate:
    path: Path
    name: str
    mtime: float
    size: int
    reason: str


class BufferedLogger:
    def __init__(self, log_file: Path, summary_only_stdout: bool = False) -> None:
        self.log_file = log_file
        self.summary_only_stdout = summary_only_stdout
        self.lines: list[str] = []

    def log(self, msg: str, *, stdout_kind: str = "default") -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {msg}"
        should_print = True
        if self.summary_only_stdout:
            should_print = stdout_kind in {"summary", "banner", "params", "error"}
        try:
            if should_print:
                print(line)
        except Exception:
            pass
        self.lines.append(line)

    def flush(self) -> None:
        if not self.lines:
            return
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a", encoding="utf-8") as fh:
                fh.write("\n".join(self.lines) + "\n")
        except Exception as exc:
            try:
                print(f"[WARN] failed to write cleanup log {self.log_file}: {exc}")
            except Exception:
                pass
        finally:
            self.lines.clear()


def non_negative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return parsed


def non_negative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="清理 Hermes 历史 session 文件")
    parser.add_argument("--retain-days", type=non_negative_int, default=RETAIN_DAYS, help=f"保留最近多少天的 .jsonl 文件，默认 {RETAIN_DAYS}")
    parser.add_argument("--dry-run", action="store_true", help="仅输出将执行的删除动作，不实际删除")
    parser.add_argument("--keep-latest", type=non_negative_int, default=0, help="每个 agent 额外保留最近 N 个 .jsonl 文件（按单个 agent 计）")
    parser.add_argument("--keep-per-agent", type=non_negative_int, default=30, help="每个 agent 最多保留 N 个 .jsonl 文件（默认 30）")
    parser.add_argument(
        "--max-delete-per-agent",
        type=non_negative_int,
        default=MAX_DELETE_PER_AGENT,
        help=f"每个 agent 单次最多删除候选文件数（jsonl + residual），默认 {MAX_DELETE_PER_AGENT}",
    )
    parser.add_argument("--max-total-size-mb", type=non_negative_float, default=None, help="每个 agent 保留的 .jsonl 文件总大小上限（MB），超出后从旧到新裁剪，keep-latest 文件优先保留")
    parser.add_argument("--summary-only-stdout", action="store_true", help="仅在 stdout 输出汇总/关键行，详细明细仍写入日志文件")
    return parser.parse_args()


def iter_agent_names(logger: BufferedLogger) -> Iterable[str]:
    if not AGENTS_BASE.exists():
        logger.log(f"[WARN] agents base 不存在，跳过: {AGENTS_BASE}")
        return []
    if not AGENTS_BASE.is_dir():
        logger.log(f"[WARN] agents base 不是目录，跳过: {AGENTS_BASE}")
        return []

    agent_names: list[str] = []
    try:
        for entry in sorted(AGENTS_BASE.iterdir(), key=lambda p: p.name):
            if entry.is_dir():
                agent_names.append(entry.name)
    except Exception as exc:
        logger.log(f"[ERR] 枚举 agent 目录失败: {exc}")
        return []
    return agent_names


def collect_session_files(agent_dir: Path, logger: BufferedLogger) -> tuple[list[SessionFile], list[SessionFile], int]:
    jsonl_files: list[SessionFile] = []
    residual_files: list[SessionFile] = []
    error_count = 0

    try:
        with os.scandir(agent_dir) as entries:
            for entry in entries:
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue

                    if entry.name.endswith(".jsonl"):
                        stat = entry.stat(follow_symlinks=False)
                        jsonl_files.append(
                            SessionFile(
                                path=Path(entry.path),
                                name=entry.name,
                                mtime=stat.st_mtime,
                                size=stat.st_size,
                            )
                        )
                        continue

                    if DELETED_RE.fullmatch(entry.name):
                        stat = entry.stat(follow_symlinks=False)
                        residual_files.append(
                            SessionFile(
                                path=Path(entry.path),
                                name=entry.name,
                                mtime=stat.st_mtime,
                                size=stat.st_size,
                            )
                        )
                except Exception as exc:
                    error_count += 1
                    logger.log(f"  [ERR] {entry.name}: 扫描失败: {exc}", stdout_kind="error")
    except Exception as exc:
        error_count += 1
        logger.log(f"  [ERR] 扫描目录失败 {agent_dir}: {exc}", stdout_kind="error")

    return jsonl_files, residual_files, error_count


def build_jsonl_delete_reasons(
    jsonl_files: list[SessionFile],
    retain_days: int,
    keep_latest: int,
    keep_per_agent: int,
    max_total_size_bytes: int | None,
) -> dict[Path, str]:
    delete_reasons: dict[Path, str] = {}
    protected_paths: set[Path] = set()
    cutoff_ts = (datetime.now() - timedelta(days=retain_days)).timestamp()

    files_by_newest = sorted(jsonl_files, key=lambda item: (item.mtime, item.name), reverse=True)
    hard_limit = keep_per_agent
    effective_keep_latest = min(keep_latest, hard_limit)

    for index, session_file in enumerate(files_by_newest):
        if effective_keep_latest and index < effective_keep_latest:
            protected_paths.add(session_file.path)
            continue

    # keep_per_agent 是硬上限：超出上限的旧文件进入候选删除队列。
    if len(files_by_newest) > hard_limit:
        for session_file in files_by_newest[hard_limit:]:
            delete_reasons[session_file.path] = f"exceeds keep_per_agent={keep_per_agent}"

    for session_file in files_by_newest:
        if session_file.path in delete_reasons:
            continue
        if session_file.mtime < cutoff_ts:
            delete_reasons[session_file.path] = f"older than {retain_days} days"

    if max_total_size_bytes is not None:
        kept_files = [item for item in files_by_newest if item.path not in delete_reasons]
        running_size = 0
        for session_file in kept_files:
            if session_file.path in protected_paths:
                running_size += session_file.size
                continue
            if running_size + session_file.size <= max_total_size_bytes:
                running_size += session_file.size
                continue
            delete_reasons[session_file.path] = f"exceeds max total size {max_total_size_bytes} bytes"

    return delete_reasons


def build_delete_candidates(
    jsonl_files: list[SessionFile],
    residual_files: list[SessionFile],
    delete_reasons: dict[Path, str],
) -> list[DeleteCandidate]:
    candidates: list[DeleteCandidate] = []
    for session_file in jsonl_files:
        reason = delete_reasons.get(session_file.path)
        if not reason:
            continue
        candidates.append(
            DeleteCandidate(
                path=session_file.path,
                name=session_file.name,
                mtime=session_file.mtime,
                size=session_file.size,
                reason=reason,
            )
        )

    for session_file in residual_files:
        candidates.append(
            DeleteCandidate(
                path=session_file.path,
                name=session_file.name,
                mtime=session_file.mtime,
                size=session_file.size,
                reason="residual",
            )
        )

    return sorted(candidates, key=lambda item: (item.mtime, item.name))


def delete_candidates(
    candidates: list[DeleteCandidate],
    dry_run: bool,
    logger: BufferedLogger,
) -> tuple[int, int, int]:
    deleted_count = 0
    deleted_size = 0
    error_count = 0

    for candidate in candidates:
        try:
            stat = candidate.path.stat()
            if not dry_run:
                candidate.path.unlink()
            deleted_count += 1
            deleted_size += stat.st_size
            prefix = "[DRY] " if dry_run else ""
            logger.log(f"  {prefix}[DEL] {candidate.name} ({stat.st_size} bytes, {candidate.reason})")
        except Exception as exc:
            error_count += 1
            logger.log(f"  [ERR] {candidate.name}: 删除失败: {exc}", stdout_kind="error")

    return deleted_count, deleted_size, error_count


def clean_agent_sessions(
    agent_name: str,
    retain_days: int,
    dry_run: bool,
    keep_latest: int,
    keep_per_agent: int,
    max_delete_per_agent: int,
    max_total_size_bytes: int | None,
    logger: BufferedLogger,
) -> tuple[int, int, int]:
    agent_dir = AGENTS_BASE / agent_name / "sessions"
    if not agent_dir.exists():
        logger.log(f"  {agent_name}: sessions 目录不存在，跳过")
        return 0, 0, 0
    if not agent_dir.is_dir():
        logger.log(f"  {agent_name}: sessions 不是目录，跳过 ({agent_dir})")
        return 0, 0, 0

    if keep_latest > keep_per_agent:
        logger.log(f"  [WARN] {agent_name}: keep_latest={keep_latest} > keep_per_agent={keep_per_agent}，将按 keep_per_agent 保护最新文件")

    jsonl_files, residual_files, scan_errors = collect_session_files(agent_dir, logger)
    delete_reasons = build_jsonl_delete_reasons(
        jsonl_files=jsonl_files,
        retain_days=retain_days,
        keep_latest=keep_latest,
        keep_per_agent=keep_per_agent,
        max_total_size_bytes=max_total_size_bytes,
    )
    candidates = build_delete_candidates(jsonl_files, residual_files, delete_reasons)
    selected_candidates = candidates[:max_delete_per_agent]
    deferred = len(candidates) - len(selected_candidates)
    if deferred > 0:
        logger.log(f"  [INFO] {agent_name}: 候选 {len(candidates)} 个，本次仅处理最旧 {len(selected_candidates)} 个，其余 {deferred} 个留到下次")
    deleted_count, deleted_size, delete_errors = delete_candidates(selected_candidates, dry_run, logger)
    return deleted_count, deleted_size, scan_errors + delete_errors


def main() -> int:
    args = parse_args()
    logger = BufferedLogger(LOG_FILE, summary_only_stdout=args.summary_only_stdout)
    max_total_size_bytes = None if args.max_total_size_mb is None else int(args.max_total_size_mb * 1024 * 1024)

    banner = "=== Session 清理开始（DRY-RUN） ===" if args.dry_run else "=== Session 清理开始 ==="
    logger.log(banner, stdout_kind="banner")
    logger.log(
        "参数: retain_days=%s, keep_latest=%s, keep_per_agent=%s, max_delete_per_agent=%s, max_total_size_mb=%s, summary_only_stdout=%s"
        % (
            args.retain_days,
            args.keep_latest,
            args.keep_per_agent,
            args.max_delete_per_agent,
            args.max_total_size_mb if args.max_total_size_mb is not None else "off",
            args.summary_only_stdout,
        ),
        stdout_kind="params",
    )

    total_deleted = 0
    total_size = 0
    total_errors = 0

    try:
        agent_names = list(iter_agent_names(logger))
        if not agent_names:
            logger.log("[WARN] 未发现任何 agent 目录")

        for agent in agent_names:
            cnt, sz, errs = clean_agent_sessions(
                agent_name=agent,
                retain_days=args.retain_days,
                dry_run=args.dry_run,
                keep_latest=args.keep_latest,
                keep_per_agent=args.keep_per_agent,
                max_delete_per_agent=args.max_delete_per_agent,
                max_total_size_bytes=max_total_size_bytes,
                logger=logger,
            )
            total_deleted += cnt
            total_size += sz
            total_errors += errs
            action_word = "模拟删除" if args.dry_run else "删除"
            logger.log(
                f"  {agent}: {action_word} {cnt} 个文件, {'预计释放' if args.dry_run else '释放'} {sz} bytes, 错误 {errs} 个",
                stdout_kind="summary",
            )

        action_word = "模拟删除" if args.dry_run else "删除"
        logger.log(
            f"总计: {action_word} {total_deleted} 个文件, {'预计释放' if args.dry_run else '释放'} {total_size} bytes, 错误 {total_errors} 个",
            stdout_kind="summary",
        )
        logger.log("=== Session 清理完成 ===\n", stdout_kind="banner")
        return 0 if total_errors == 0 else 1
    finally:
        logger.flush()


if __name__ == "__main__":
    raise SystemExit(main())
