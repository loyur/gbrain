#!/usr/bin/env python3
"""Run one bounded Rainevo wiki compile window with tiered model routing."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Sequence


def _find_workspace_root(start: Path) -> Path:
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    return Path(__file__).resolve().parents[3]

WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
LOCK_ROOT = WORKSPACE_ROOT / "run" / "locks"
VALID_DOMAINS = ("ai", "finance", "reading")
LOCK_STALE_SECONDS = 6 * 60 * 60


@dataclass(frozen=True)
class TierConfig:
    label: str
    model_chain: str
    max_jobs_per_domain: int
    workers: int
    batch_size: int
    inter_file_delay: float


@dataclass(frozen=True)
class SourceConfig:
    label: str
    raw_dir: Path | None = None
    category: str | None = None


TIERS: dict[str, TierConfig] = {
    "low": TierConfig(
        label="27b",
        model_chain="smallcode-llama/qwen27b",
        max_jobs_per_domain=1,
        workers=1,
        batch_size=1,
        inter_file_delay=0.3,
    ),
    "medium": TierConfig(
        label="glm",
        # 中低难度只走 glm-5-turbo。
        model_chain="zai/glm-5-turbo",
        max_jobs_per_domain=2,
        workers=1,
        batch_size=1,
        inter_file_delay=0.3,
    ),
    "high": TierConfig(
        label="xuanwu",
        model_chain="deepseek/deepseek-v4-flash",
        max_jobs_per_domain=3,
        workers=1,
        batch_size=1,
        inter_file_delay=1.0,
    ),
}

NOTE_SOURCES_BY_DOMAIN: dict[str, tuple[SourceConfig, ...]] = {
    "finance": (
        SourceConfig("note-stock", WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/个股", "个股分析"),
        SourceConfig("note-industry", WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/行业", "行业基本面研究"),
        SourceConfig("note-investment", WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/投资笔记", "投资复盘"),
    ),
}


class DirLock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.info_path = path / "owner.json"
        self.acquired = False

    def __enter__(self) -> "DirLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._break_stale_lock()
        try:
            self.path.mkdir()
            self.acquired = True
            self.info_path.write_text(
                json.dumps({"pid": os.getpid(), "created_at": datetime.now().isoformat()}, ensure_ascii=False),
                encoding="utf-8",
            )
        except FileExistsError:
            raise SystemExit(f"lock already held: {self.path}")
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()

    def release(self) -> None:
        if self.acquired:
            try:
                self.info_path.unlink(missing_ok=True)
                self.path.rmdir()
            except OSError:
                pass
            self.acquired = False

    def _break_stale_lock(self) -> None:
        if not self.path.exists():
            return
        stale = False
        pid = None
        try:
            payload = json.loads(self.info_path.read_text(encoding="utf-8"))
            pid = int(payload.get("pid") or 0)
        except Exception:
            stale = True

        if pid:
            try:
                os.kill(pid, 0)
            except OSError:
                stale = True

        try:
            age_seconds = datetime.now().timestamp() - self.path.stat().st_mtime
            if age_seconds > LOCK_STALE_SECONDS:
                stale = True
        except OSError:
            stale = True

        if stale:
            try:
                self.info_path.unlink(missing_ok=True)
                self.path.rmdir()
                print(f"[wiki_compile_window] removed stale lock: {self.path}", file=sys.stderr)
            except OSError:
                pass


def parse_domains(value: str) -> list[str]:
    if value == "all":
        return list(VALID_DOMAINS)
    domains = [item.strip() for item in value.split(",") if item.strip()]
    invalid = [item for item in domains if item not in VALID_DOMAINS]
    if invalid:
        raise argparse.ArgumentTypeError(f"invalid domain(s): {', '.join(invalid)}")
    return domains


def run_domain(
    *,
    tier: str,
    cfg: TierConfig,
    domain: str,
    source: SourceConfig,
    run_stamp: str,
    args: argparse.Namespace,
) -> dict[str, object]:
    run_id = f"wiki-{cfg.label}-{tier}-{domain}-{source.label}-{run_stamp}"
    cmd = [
        sys.executable,
        "-m",
        "skills.rainevo.wiki_manager",
        "compile",
        "--domain",
        domain,
        "--run-id",
        run_id,
        "--max-jobs",
        str(args.max_jobs_per_domain or cfg.max_jobs_per_domain),
        "--workers",
        str(args.workers or cfg.workers),
        "--batch-size",
        str(args.batch_size or cfg.batch_size),
        "--peak-behavior",
        "normal",
        "--inter-file-delay",
        str(args.inter_file_delay if args.inter_file_delay is not None else cfg.inter_file_delay),
    ]
    if source.raw_dir is not None:
        cmd.extend(["--raw-dir", str(source.raw_dir)])
    if source.category is not None:
        cmd.extend(["--category", source.category])
    if args.since:
        cmd.extend(["--since", args.since])
    if args.plan_only:
        cmd.append("--plan-only")
    if args.dry_run:
        cmd.append("--dry-run")

    env = os.environ.copy()
    env["WIKI_COMPILE_MODEL_CHAIN"] = cfg.model_chain
    env["_WIKI_COMPILE_MODEL_CHAIN"] = cfg.model_chain
    env.setdefault("HERMES_WORKSPACE", str(WORKSPACE_ROOT))

    try:
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            env=env,
            timeout=args.timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "domain": domain,
            "source": source.label,
            "run_id": run_id,
            "returncode": 124,
            "command": cmd,
            "stdout_tail": (exc.stdout or "")[-6000:] if isinstance(exc.stdout, str) else "",
            "stderr_tail": f"domain compile timed out after {args.timeout_seconds}s",
        }
    return {
        "domain": domain,
        "source": source.label,
        "run_id": run_id,
        "returncode": proc.returncode,
        "command": cmd,
        "stdout_tail": proc.stdout[-6000:],
        "stderr_tail": proc.stderr[-4000:],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", choices=sorted(TIERS), required=True)
    parser.add_argument("--domains", type=parse_domains, default=list(VALID_DOMAINS))
    parser.add_argument("--max-jobs-per-domain", type=int)
    parser.add_argument("--workers", type=int)
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--inter-file-delay", type=float)
    parser.add_argument("--timeout-seconds", type=int, default=1800)
    parser.add_argument("--since", help="ISO8601 lower bound for source mtime")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--include-note", dest="include_note", action="store_true", default=True)
    parser.add_argument("--no-note", dest="include_note", action="store_false")
    parser.add_argument("--json", action="store_true")
    return parser


def sources_for_domain(domain: str, include_note: bool) -> list[SourceConfig]:
    sources = [SourceConfig("raw")]
    if include_note:
        for source in NOTE_SOURCES_BY_DOMAIN.get(domain, ()):
            if source.raw_dir is not None and source.raw_dir.exists():
                sources.append(source)
    return sources


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = TIERS[args.tier]

    max_jobs = args.max_jobs_per_domain or cfg.max_jobs_per_domain
    if max_jobs < 1:
        parser.error("--max-jobs-per-domain must be >= 1")

    run_stamp = datetime.now().strftime("%Y%m%d-%H%M")
    results: list[dict[str, object]] = []
    lock_path = LOCK_ROOT / f"wiki-compile-{args.tier}.lock"

    with DirLock(lock_path) as lock:
        def _release_and_exit(_signum: int, _frame: object) -> None:
            lock.release()
            raise SystemExit(130)

        previous_handlers = {}
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, _release_and_exit)

        for domain in args.domains:
            for source in sources_for_domain(domain, args.include_note):
                results.append(
                    run_domain(
                        tier=args.tier,
                        cfg=cfg,
                        domain=domain,
                        source=source,
                        run_stamp=run_stamp,
                        args=args,
                    )
                )

        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)

    ok = all(item["returncode"] == 0 for item in results)
    payload = {
        "ok": ok,
        "tier": args.tier,
        "label": cfg.label,
        "model_chain": cfg.model_chain,
        "max_jobs_per_domain": max_jobs,
        "domains": args.domains,
        "include_note": args.include_note,
        "results": results,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(payload, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
