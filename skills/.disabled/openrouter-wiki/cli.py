#!/usr/bin/env python3
"""CLI entry point for openrouter-wiki skill — OpenRouter remote model.

Since the directory name contains a hyphen, we use importlib.util to load
the sibling runtime module instead of a normal import statement.

Usage:
    python3 skills/openrouter-wiki/cli.py --mode wiki-news --title "标题" --text "正文"
    python3 skills/openrouter-wiki/cli.py --mode log-summary --text "日志"
    python3 skills/openrouter-wiki/cli.py --dry-run --text "test"
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()

# Load sibling runtime via spec_from_file_location (hyphen in dir name)
_runtime_path = Path(__file__).resolve().parent / "runtime.py"
_spec = importlib.util.spec_from_file_location("openrouter_wiki_runtime", _runtime_path)
assert _spec is not None and _spec.loader is not None
_runtime = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_runtime)

# Inline model config (mirrors registry.json models.openrouter)
MODEL_INFO = {
    "alias": "nvidia/nemotron-3-super-120b-a12b:free",
    "endpoint": "https://openrouter.ai/api/v1",
    "api_key_env": "OPENROUTER_API_KEY",
    "runtime": "openrouter",
    "max_tokens": 2048,
    "request_timeout_seconds": 120,
    "temperature": 0,
}


def main(argv: list[str] | None = None) -> int:
    return _runtime.main(argv, MODEL_INFO)


if __name__ == "__main__":
    raise SystemExit(main())
