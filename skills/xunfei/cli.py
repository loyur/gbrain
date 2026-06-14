#!/usr/bin/env python3
"""CLI entry point for xunfei skill — 讯飞 Astron Code remote model.

Usage:
    python3 -m skills.xunfei.cli --text "你好" --dry-run
    python3 -m skills.xunfei.cli --text "总结以下内容" --file input.txt
    python3 -m skills.xunfei.cli --text "分析" --system-prompt "你是分析师"
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.xunfei.runtime import main as runtime_main  # noqa: E402

# Inline model config (mirrors registry.json models.xunfei)
MODEL_INFO = {
    "alias": "astron-code-latest",
    "endpoint": "https://maas-coding-api.cn-huabei-1.xf-yun.com/v2",
    "api_key_env": "XUNFEI_API_KEY",
    "max_tokens": 32768,
    "request_timeout_seconds": 120,
    "temperature": 0,
}


def main(argv: list[str] | None = None) -> int:
    return runtime_main(argv, MODEL_INFO)


if __name__ == "__main__":
    raise SystemExit(main())
