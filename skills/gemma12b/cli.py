#!/usr/bin/env python3
"""CLI entry point for gemma12b skill — Gemma 4 12B local sidecar.

Usage:
    python3 -m skills.gemma12b.cli --mode chat-smoke --text "你好"
    python3 -m skills.gemma12b.cli --mode json-classify --text "任务描述" --json
    python3 -m skills.gemma12b.cli --mode log-summary --file logfile.txt --json
    python3 -m skills.gemma12b.cli --mode simple-exec-candidate --text "修改config" --json
    python3 -m skills.gemma12b.cli --dry-run --text "test"
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.gemma12b.runtime import main as runtime_main  # noqa: E402

# Inline model config (mirrors registry.json models.gemma4-12b-sidecar)
MODEL_INFO = {
    "alias": "gemma12b",
    "endpoint": "http://127.0.0.1:18113/v1",
    "runtime": "llama.cpp",
    "server_binary": "/opt/homebrew/bin/llama-server",
    "model_path": str(WORKSPACE_ROOT / "models" / "gguf" / "gemma-4-12b-it" / "gemma-4-12B-it-Q4_K_M.gguf"),
    "draft_model_path": str(WORKSPACE_ROOT / "models" / "gguf" / "gemma-4-12b-it" / "MTP" / "gemma-4-12b-it-Q8_0-MTP.gguf"),
    "context_tokens": 65536,
    "gpu_layers": 99,
    "draft_gpu_layers": 99,
    "spec_draft_n_max": 3,
    "max_tokens": 700,
    "ttl_seconds": 300,
}


def main(argv: list[str] | None = None) -> int:
    return runtime_main(argv, MODEL_INFO)


if __name__ == "__main__":
    raise SystemExit(main())
