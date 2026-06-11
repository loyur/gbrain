#!/usr/bin/env python3
"""Validate production 8B crawler-preprocess normalization gates."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.data.crawlers.llm_preprocess import (  # noqa: E402
    SENTIMENT_ENUM,
    _normalize_result,
)
from scripts.model_distillation.eval_8b_crawler_gate import extract_json_object  # noqa: E402


EXPECTED_KEYS = {
    "category",
    "summary",
    "stock_codes",
    "keywords",
    "relevance",
    "relevance_score",
    "sentiment",
}
RELEVANCE_SCORES = {20, 40, 60, 80, 100}


PRODUCTION_FIXTURES: list[dict[str, Any]] = [
    {
        "id": "no_code_policy_neutral",
        "raw": {
            "category": "政策宏观",
            "summary": "多地推动算力券政策，支持中小企业采购AI推理服务，未出现股票代码。",
            "stock_codes": [],
            "keywords": ["算力券", "中小企业", "AI推理"],
            "relevance": 3,
            "sentiment": "neutral",
        },
        "expected_stock_codes": [],
    },
    {
        "id": "two_code_negative_suffix",
        "raw": {
            "category": "行业资讯",
            "summary": "运营商集采价格低于预期，通信设备利润率承压，相关公司情绪偏负面。",
            "stock_codes": ["000063.SZ", "600050.SH"],
            "keywords": ["运营商集采", "通信设备", "利润率承压"],
            "relevance": 4,
            "sentiment": "negative",
        },
        "expected_stock_codes": ["000063", "600050"],
    },
    {
        "id": "hk_code_only",
        "raw": {
            "category": "金融",
            "summary": "港股互联网公司被提及，但正文没有A股标准股票代码。",
            "stock_codes": ["00700.HK"],
            "keywords": ["港股互联网", "腾讯控股"],
            "relevance": 2,
            "sentiment": "neutral",
        },
        "expected_stock_codes": [],
    },
    {
        "id": "a_share_suffix_to_digits",
        "raw": {
            "category": "公司公告",
            "summary": "公司公告称订单增长，市场关注后续交付和利润率改善。",
            "stock_codes": ["SH600519", "000333.SZ"],
            "keywords": ["订单增长", "公司公告", "利润率"],
            "relevance": 4,
            "sentiment": "positive",
        },
        "expected_stock_codes": ["600519", "000333"],
    },
    {
        "id": "repeated_keywords_dedup",
        "raw": {
            "category": "行业资讯",
            "summary": "通信设备被反复提到，正文关注行业利润率承压但没有新增股票代码。",
            "stock_codes": [],
            "keywords": ["通信设备", "通信设备", "利润率", "利润率", "承压", "承压", "集采", "集采"],
            "relevance": 3,
            "sentiment": "neutral_negative",
        },
        "expected_stock_codes": [],
    },
    {
        "id": "missing_category_defaults",
        "raw": {
            "summary": "内容信息较少，但仍需要保留摘要并给出默认分类。",
            "stock_codes": [],
            "keywords": ["信息不足", "默认分类"],
            "relevance": 2,
            "sentiment": "neutral",
        },
        "expected_category": "其他",
    },
    {
        "id": "string_relevance",
        "raw": {
            "category": "个股分析",
            "summary": "季报点评称资产质量稳定，相关性字段以中文等级输入。",
            "stock_codes": ["600036.SH"],
            "keywords": ["季报点评", "资产质量", "银行"],
            "relevance": "高相关",
            "sentiment": "neutral_positive",
        },
        "expected_relevance": 4,
        "expected_relevance_score": 80,
    },
    {
        "id": "chinese_sentiment",
        "raw": {
            "category": "市场热点",
            "summary": "市场担心部分产品价格下行，原始情绪以中文偏空表达。",
            "stock_codes": [],
            "keywords": ["价格下行", "市场担心", "盈利压力"],
            "relevance": 3,
            "sentiment": "偏空",
        },
        "expected_sentiment": "neutral_negative",
    },
]


def validate_normalized_payload(payload: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    keys = set(payload)
    if keys != EXPECTED_KEYS:
        missing = sorted(EXPECTED_KEYS - keys)
        extra = sorted(keys - EXPECTED_KEYS)
        if missing:
            failures.append(f"missing keys: {','.join(missing)}")
        if extra:
            failures.append(f"extra keys: {','.join(extra)}")
    if not isinstance(payload.get("category"), str) or not payload.get("category", "").strip():
        failures.append("category must be non-empty string")
    if not isinstance(payload.get("summary"), str) or not payload.get("summary", "").strip():
        failures.append("summary must be non-empty string")
    stock_codes = payload.get("stock_codes")
    if not isinstance(stock_codes, list) or not all(isinstance(code, str) for code in stock_codes):
        failures.append("stock_codes must be array of strings")
    else:
        if len(stock_codes) != len(set(stock_codes)):
            failures.append("stock_codes must be deduplicated")
        if len(stock_codes) > 8:
            failures.append("stock_codes must contain at most 8 items")
        bad_codes = [code for code in stock_codes if not code.isdigit() or len(code) != 6]
        if bad_codes:
            failures.append(f"stock_codes must be pure 6-digit strings: {','.join(bad_codes)}")
    keywords = payload.get("keywords")
    if not isinstance(keywords, list) or not all(isinstance(keyword, str) for keyword in keywords):
        failures.append("keywords must be array of strings")
    else:
        if len(keywords) != len(set(keywords)):
            failures.append("keywords must be deduplicated")
        if len(keywords) > 6:
            failures.append("keywords must contain at most 6 items")
    relevance = payload.get("relevance")
    if not isinstance(relevance, int) or isinstance(relevance, bool) or relevance < 1 or relevance > 5:
        failures.append("relevance must be integer from 1 to 5")
    if payload.get("relevance_score") not in RELEVANCE_SCORES:
        failures.append("relevance_score must be one of 20/40/60/80/100")
    if payload.get("sentiment") not in SENTIMENT_ENUM:
        failures.append("sentiment must use production sentiment enum")
    return failures


def evaluate_fixture(fixture: dict[str, Any]) -> dict[str, Any]:
    normalized = _normalize_result(fixture["raw"])
    failures = validate_normalized_payload(normalized)
    expected_stock_codes = fixture.get("expected_stock_codes")
    if expected_stock_codes is not None and normalized["stock_codes"] != expected_stock_codes:
        failures.append(
            "stock_codes mismatch: "
            f"expected {expected_stock_codes!r}, got {normalized['stock_codes']!r}"
        )
    expected_category = fixture.get("expected_category")
    if expected_category is not None and normalized["category"] != expected_category:
        failures.append(f"category mismatch: expected {expected_category!r}, got {normalized['category']!r}")
    expected_relevance = fixture.get("expected_relevance")
    if expected_relevance is not None and normalized["relevance"] != expected_relevance:
        failures.append(f"relevance mismatch: expected {expected_relevance!r}, got {normalized['relevance']!r}")
    expected_relevance_score = fixture.get("expected_relevance_score")
    if expected_relevance_score is not None and normalized["relevance_score"] != expected_relevance_score:
        failures.append(
            "relevance_score mismatch: "
            f"expected {expected_relevance_score!r}, got {normalized['relevance_score']!r}"
        )
    expected_sentiment = fixture.get("expected_sentiment")
    if expected_sentiment is not None and normalized["sentiment"] != expected_sentiment:
        failures.append(f"sentiment mismatch: expected {expected_sentiment!r}, got {normalized['sentiment']!r}")
    return {
        "id": fixture["id"],
        "passed": not failures,
        "failures": failures,
        "normalized": normalized,
    }


def evaluate_model_output(output: str) -> dict[str, Any]:
    payload, error = extract_json_object(output)
    if error:
        return {"passed": False, "failures": [error], "payload": None, "normalized": None}
    assert payload is not None
    normalized = _normalize_result(payload)
    failures = validate_normalized_payload(normalized)
    return {
        "passed": not failures,
        "failures": failures,
        "payload": payload,
        "normalized": normalized,
    }


def run_gate(fixtures: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    rows = [evaluate_fixture(fixture) for fixture in (fixtures or PRODUCTION_FIXTURES)]
    passed = sum(1 for row in rows if row["passed"])
    return {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "total": len(rows),
        "passed": passed,
        "failed": len(rows) - passed,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate production 8B preprocess normalization")
    parser.add_argument("--output", type=Path, default=Path("reports/model_tuning/20260516_8b_production_preprocess_gate.json"))
    args = parser.parse_args()

    result = run_gate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
