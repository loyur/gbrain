#!/usr/bin/env python3
"""On-demand wrapper for the production 8B crawler preprocessing model."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes" / "workspace")).expanduser()
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.framework.models import NewsItem  # noqa: E402


def load_input(args: argparse.Namespace) -> dict[str, Any]:
    if args.input_json:
        return json.loads(Path(args.input_json).read_text(encoding="utf-8"))
    return {
        "msg_id": args.msg_id,
        "source": args.source,
        "title": args.title or "",
        "content": args.content or "",
        "url": args.url or "",
        "category": args.category or "",
    }


def main(argv: list[str] | None, model_info: dict[str, Any]) -> int:
    parser = argparse.ArgumentParser(description="Run crawler-8b preprocessing")
    parser.add_argument("--input-json", help="JSON file with NewsItem-like fields")
    parser.add_argument("--msg-id", default="localmodel-crawler-8b")
    parser.add_argument("--source", default="localmodel")
    parser.add_argument("--title")
    parser.add_argument("--content")
    parser.add_argument("--url", default="")
    parser.add_argument("--category", default="")
    parser.add_argument("--output", help="Optional output JSON path")
    args = parser.parse_args(argv)

    runtime = str(model_info.get("runtime") or "mlx")
    if runtime == "llama":
        os.environ["SF_CRAWLER_PREPROCESS_BACKEND"] = "llama"
        os.environ["SF_CRAWLER_PREPROCESS_LLAMA_BASE_URL"] = str(model_info["endpoint"])
        os.environ["SF_CRAWLER_PREPROCESS_LLAMA_MODEL"] = str(model_info["alias"])
        os.environ["SF_CRAWLER_PREPROCESS_MODEL_NAME"] = "OpenClaw crawler 8B llama canary"
    else:
        os.environ["SF_CRAWLER_PREPROCESS_BACKEND"] = "mlx"
        os.environ["SF_CRAWLER_PREPROCESS_MLX_MODEL_PATH"] = model_info["model_path"]
        os.environ["SF_CRAWLER_PREPROCESS_MLX_ADAPTER_PATH"] = model_info["adapter_path"]
        os.environ["SF_CRAWLER_PREPROCESS_MLX_FALLBACK"] = "0"

    from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item

    data = load_input(args)
    item = NewsItem(
        msg_id=str(data.get("msg_id") or args.msg_id),
        source=str(data.get("source") or args.source),
        title=str(data.get("title") or ""),
        content=str(data.get("content") or ""),
        url=str(data.get("url") or ""),
        category=str(data.get("category") or ""),
        stock_codes=[str(code) for code in data.get("stock_codes", [])],
        extra=dict(data.get("extra") or {}),
    )
    processed = preprocess_news_item(item, source_name=item.source)
    payload = processed.extra.get("llm_preprocess") if processed.extra else None
    result = {
        "ok": isinstance(payload, dict),
        "model": "crawler-8b",
        "runtime": model_info["runtime"],
        "payload": payload,
        "item": {
            "msg_id": processed.msg_id,
            "source": processed.source,
            "title": processed.title,
            "category": processed.category,
            "stock_codes": processed.stock_codes,
            "extra": processed.extra,
        },
    }
    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if result["ok"] else 1
