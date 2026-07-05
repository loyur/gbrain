#!/usr/bin/env python3
"""CLI entry point for xunfei skill — 已迁移到 glm-5-turbo（讯飞 key 到期不续费）。

入口名 `skills.xunfei.cli` 保留不变（daily_info_preprocess 等历史调用方依赖它），
但内部实际调用 glm-5-turbo（zai coding endpoint），不再访问讯飞 maas-coding-api。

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

# Model config — 已从讯飞 astron-code-latest 迁移到 glm-5-turbo (zai coding endpoint)。
# api_key 优先用 GLM_API_KEY，兼容 ZHIPU_API_KEY / ZHIPUAI_API_KEY。
MODEL_INFO = {
    "alias": "glm-5-turbo",
        "endpoint": "https://open.bigmodel.cn/api/coding/paas/v4",
    "api_key_env": "GLM_API_KEY",
    "api_key_fallback_envs": ("ZHIPU_API_KEY", "ZHIPUAI_API_KEY"),
    "max_tokens": 32768,
    "request_timeout_seconds": 120,
    "temperature": 0,
}


def main(argv: list[str] | None = None) -> int:
    return runtime_main(argv, MODEL_INFO)


if __name__ == "__main__":
    raise SystemExit(main())
