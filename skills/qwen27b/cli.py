#!/usr/bin/env python3
"""CLI entry point for qwen27b skill — Qwen3.6 27B MTP read-only helper.

Usage:
    python3 -m skills.qwen27b.cli --mode log-summary --text "日志摘要"
    python3 -m skills.qwen27b.cli --mode wiki-news --title "标题" --text "正文"
    python3 -m skills.qwen27b.cli --dry-run --text "test"
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.qwen27b.runtime import main as runtime_main  # noqa: E402

# Inline model config (mirrors registry.json models.xuanwu-qwen36-27b-mtp)
MODEL_INFO = {
    "alias": "qwen27b",
    "endpoint": "http://127.0.0.1:18085/v1",
    "runtime": "llama.cpp",
    "host": "127.0.0.1",
    "port": 18085,
    "context_tokens": 65536,
    "max_tokens": 32768,
    "temperature": 0,
    "request_timeout_seconds": 600,
    "ttl_seconds": 900,
    "mtp_enabled": True,
}


def main(argv: list[str] | None = None) -> int:
    return runtime_main(argv, MODEL_INFO)


if __name__ == "__main__":
    raise SystemExit(main())
