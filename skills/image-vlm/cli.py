#!/usr/bin/env python3
"""CLI entry point for image-vlm skill — local image/OCR understanding.

Since the directory name contains a hyphen, we use importlib.util to load
the sibling runtime module instead of a normal import statement.

Usage:
    python3 skills/image-vlm/cli.py --image photo.png --mode describe
    python3 skills/image-vlm/cli.py --image scan.jpg --mode ocr
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()

# Load sibling runtime via spec_from_file_location (hyphen in dir name)
_runtime_path = Path(__file__).resolve().parent / "runtime.py"
_spec = importlib.util.spec_from_file_location("image_vlm_runtime", _runtime_path)
_runtime = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_runtime)

# Inline model config (mirrors registry.json models.image-vlm)
MODEL_INFO = {
    "primary_alias": "hermes-gemma4-e4b",
    "fallback_alias": "hermes-gemma4-e4b",
    "endpoint": "http://127.0.0.1:18085/v1",
    "runtime": "llama.cpp",
    "context_tokens": 32768,
    "max_tokens": 700,
    "request_timeout_seconds": 180,
    "ttl_seconds": 1800,
}


def main(argv: list[str] | None = None) -> int:
    return _runtime.main(argv, MODEL_INFO)


if __name__ == "__main__":
    raise SystemExit(main())
