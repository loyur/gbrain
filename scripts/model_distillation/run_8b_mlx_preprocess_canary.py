#!/usr/bin/env python3
"""Run a small opt-in MLX backend canary for production crawler preprocessing."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

os.environ.setdefault("SF_CRAWLER_PREPROCESS_BACKEND", "mlx")
os.environ.setdefault("SF_CRAWLER_PREPROCESS_MLX_FALLBACK", "0")

from scripts.model_distillation.eval_8b_production_preprocess_gate import validate_normalized_payload  # noqa: E402
from skills.SupremeFormless.core.framework.models import NewsItem  # noqa: E402
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item  # noqa: E402


CANARY_CASES: list[dict[str, str]] = [
    {
        "id": "canary_no_code_policy",
        "title": "多地推动算力券政策支持中小企业采购AI服务",
        "content": "新闻称多地推动算力券政策，支持中小企业采购 AI 推理服务，但未出现股票代码或上市公司简称。",
        "expected_stock_codes": [],
    },
    {
        "id": "canary_two_code_negative",
        "title": "运营商集采价格低于预期",
        "content": "000063.SZ 和 600050.SH 被报道运营商集采价格低于预期，市场担心通信设备利润率承压。",
        "expected_stock_codes": ["000063", "600050"],
    },
    {
        "id": "canary_hk_code_excluded",
        "title": "港股互联网板块波动",
        "content": "报道提到腾讯控股 00700.HK 和港股互联网板块，未出现 A 股标准股票代码。",
        "expected_stock_codes": [],
    },
    {
        "id": "canary_false_positive_digits",
        "title": "校园科技节报名开始",
        "content": "活动编号 123456 不是股票代码，文章介绍校园科技节报名流程，没有财经内容。",
        "expected_stock_codes": [],
    },
    {
        "id": "canary_three_codes_positive",
        "title": "工程机械出口改善",
        "content": "600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。",
        "expected_stock_codes": ["600031", "000425", "603338"],
    },
]


def run_case(case: dict[str, str]) -> dict[str, Any]:
    item = NewsItem(
        msg_id=case["id"],
        title=case["title"],
        content=case["content"],
        source="8b-mlx-canary",
    )
    started = time.monotonic()
    processed = preprocess_news_item(item, source_name="8b-mlx-canary")
    elapsed = time.monotonic() - started
    payload = processed.extra.get("llm_preprocess") if processed.extra else None
    failures: list[str] = []
    if not isinstance(payload, dict):
        failures.append("missing llm_preprocess payload")
    else:
        failures.extend(validate_normalized_payload(payload))
        expected_stock_codes = case.get("expected_stock_codes")
        if expected_stock_codes is not None and payload.get("stock_codes") != expected_stock_codes:
            failures.append(
                "stock_codes mismatch: "
                f"expected {expected_stock_codes!r}, got {payload.get('stock_codes')!r}"
            )
    return {
        "id": case["id"],
        "elapsed_sec": round(elapsed, 3),
        "passed": not failures,
        "failures": failures,
        "payload": payload,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run an MLX backend canary for 8B crawler preprocessing")
    parser.add_argument("--output", type=Path, default=Path("reports/model_tuning/20260516_8b_v9_mlx_backend_canary.json"))
    parser.add_argument("--limit", type=int, default=len(CANARY_CASES))
    args = parser.parse_args()

    rows = [run_case(case) for case in CANARY_CASES[: args.limit]]
    result = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "backend": os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", ""),
        "total": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "failed": sum(1 for row in rows if not row["passed"]),
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
