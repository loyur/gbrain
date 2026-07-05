from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from ._shared import WIKI_ROOT, WORKSPACE_ROOT, ensure_dir

CLOUD_ROUTE_THRESHOLD = 200 * 1024
# 1M-token context models (e.g. deepseek-v4-flash) can handle ~4MB text.
# If compiled wiki exceeds 4MB, alert is written but execution continues (passthrough).
# Oversized wikis should be dispatched to Xuanwu for dedicated pruning.
DEFAULT_COMPILED_MAX_BYTES = 4 * 1024 * 1024  # 4MB ≈ 1M tokens with headroom for prompt + output
ARCHIVE_ROOT = Path(os.environ.get("WIKI_SIZE_GATE_ARCHIVE_ROOT", "~/.hermes/state/wiki-archive")).expanduser()
ALERTS_PATH = Path(os.environ.get("WIKI_SIZE_GATE_ALERTS", "~/.hermes/state/wiki_size_gate/alerts.jsonl")).expanduser()
_RUNTIME_MAX_BYTES: int | None = None
_RUNTIME_STRATEGY: str | None = None


@dataclass(frozen=True)
class SizeGateResult:
    path: Path
    action: str
    ok: bool
    original_bytes: int
    written_bytes: int = 0
    split_files: tuple[Path, ...] = ()
    archive_path: Path | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": _display_path(self.path),
            "action": self.action,
            "ok": self.ok,
            "original_bytes": self.original_bytes,
            "written_bytes": self.written_bytes,
            "split_files": [_display_path(path) for path in self.split_files],
            "archive_path": _display_path(self.archive_path) if self.archive_path else None,
            "error": self.error,
        }


def configured_max_bytes(default: int = DEFAULT_COMPILED_MAX_BYTES) -> int:
    if _RUNTIME_MAX_BYTES is not None:
        return max(2049, _RUNTIME_MAX_BYTES)
    return max(2049, _int_env("WIKI_COMPILE_COMPILED_MAX_BYTES", default))


def configure_size_gate(config: Any) -> None:
    global _RUNTIME_MAX_BYTES, _RUNTIME_STRATEGY
    max_bytes = getattr(config, "compiled_max_bytes", None)
    strategy = getattr(config, "compiled_size_strategy", None)
    _RUNTIME_MAX_BYTES = int(max_bytes) if max_bytes else None
    _RUNTIME_STRATEGY = str(strategy).strip().lower() if strategy else None


def configured_strategy(default: str = "passthrough") -> str:
    return _RUNTIME_STRATEGY or os.environ.get("WIKI_COMPILE_COMPILED_SIZE_STRATEGY", default).strip().lower() or default


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def byte_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _display_path(path: Path) -> str:
    try:
        return path.relative_to(WORKSPACE_ROOT).as_posix()
    except ValueError:
        return str(path)


def _append_alert(payload: dict[str, Any]) -> None:
    payload = {"ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), **payload}
    ensure_dir(ALERTS_PATH.parent)
    with ALERTS_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def _archive_existing(path: Path, *, reason: str) -> Path | None:
    if not path.exists():
        return None
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        rel = path.relative_to(WIKI_ROOT)
    except ValueError:
        rel = Path(path.name)
    archive_path = ARCHIVE_ROOT / day / reason / rel
    ensure_dir(archive_path.parent)
    shutil.copy2(path, archive_path)
    return archive_path


def enforce_compiled_size(
    path: Path,
    content: str,
    *,
    dry_run: bool = False,
    max_bytes: int | None = None,
    archive_existing: bool = False,
    strategy: str | None = None,
) -> SizeGateResult:
    max_bytes = max_bytes or configured_max_bytes()
    if not content or not content.strip():
        existing_size = path.stat().st_size if path.exists() else 0
        _append_alert({"path": _display_path(path), "action": "reject_empty", "bytes": 0, "existing_bytes": existing_size})
        return SizeGateResult(path=path, action="reject_empty", ok=False, original_bytes=0, error="empty content rejected")
    original_bytes = byte_len(content)
    strategy = strategy or configured_strategy()

    if original_bytes <= CLOUD_ROUTE_THRESHOLD:
        # Normal write: compiled output within local-model-safe range
        if not dry_run:
            ensure_dir(path.parent)
            path.write_text(content, encoding="utf-8")
        return SizeGateResult(path=path, action="write", ok=True, original_bytes=original_bytes, written_bytes=original_bytes)

    if original_bytes <= max_bytes:
        # Cloud-route range: 200KB < size <= 4MB — allowed through,
        # but flagged as cloud-routed. Caller should ensure cloud model was used.
        if not dry_run:
            ensure_dir(path.parent)
            path.write_text(content, encoding="utf-8")
        _append_alert({"path": _display_path(path), "action": "cloud_route", "bytes": original_bytes, "max_bytes": max_bytes})
        return SizeGateResult(path=path, action="cloud_route", ok=True, original_bytes=original_bytes, written_bytes=original_bytes)

    # Oversize: > 4MB
    if strategy == "reject":
        error = f"compiled file exceeds max bytes: {original_bytes} > {max_bytes}"
        _append_alert({"path": _display_path(path), "action": "reject", "bytes": original_bytes, "error": error})
        return SizeGateResult(path=path, action="reject", ok=False, original_bytes=original_bytes, error=error)

    # "passthrough": write the file as-is (alert only, no automatic split).
    # Any semantic split must happen through LLM decision (Xuanwu), not automatically.
    if not dry_run:
        ensure_dir(path.parent)
        path.write_text(content, encoding="utf-8")
    _append_alert({"path": _display_path(path), "action": strategy, "bytes": original_bytes})
    return SizeGateResult(path=path, action=strategy, ok=True, original_bytes=original_bytes, written_bytes=original_bytes)


def scan_compiled_oversize(root: Path | None = None, *, max_bytes: int | None = None) -> list[dict[str, Any]]:
    max_bytes = max_bytes or configured_max_bytes()
    scan_root = root or WIKI_ROOT
    oversize: list[dict[str, Any]] = []
    for path in sorted(scan_root.rglob("*.md")):
        if not path.is_file() or "compiled" not in path.parts:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > max_bytes:
            oversize.append({"path": _display_path(path), "bytes": size, "max_bytes": max_bytes})
    return oversize


def assert_no_compiled_oversize(root: Path | None = None, *, max_bytes: int | None = None) -> None:
    oversize = scan_compiled_oversize(root, max_bytes=max_bytes)
    if oversize:
        sample = ", ".join(f"{item['path']}={item['bytes']}" for item in oversize[:5])
        raise RuntimeError(f"compiled size gate failed: {len(oversize)} file(s) exceed limit; {sample}")


def summarize_oversize(oversize: Iterable[dict[str, Any]]) -> dict[str, Any]:
    items = list(oversize)
    return {
        "ok": not items,
        "oversize_count": len(items),
        "oversize_files": items,
    }
