#!/usr/bin/env python3
"""Validate 8B crawler-preprocess JSON outputs against promotion gates."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


REQUIRED_KEYS = ("category", "summary", "stock_codes", "keywords", "relevance", "sentiment")
SENTIMENT_VALUES = {"positive", "neutral", "negative"}
STOCK_CODE_RE = re.compile(r"\b\d{6}\.(?:SH|SZ|BJ)\b")
MAX_KEYWORDS = 12


def extract_json_object(text: str) -> tuple[dict[str, Any] | None, str | None]:
    stripped = text.strip()
    if not stripped:
        return None, "empty output"
    if stripped.startswith("<think") or "</think>" in stripped:
        return None, "thinking tags present"
    if stripped.startswith("```") or "```" in stripped:
        return None, "markdown fence present"
    if not stripped.startswith("{") or not stripped.endswith("}"):
        return None, "output must start with { and end with }"
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError as exc:
        return None, f"json parse failed: {exc.msg}"
    if not isinstance(payload, dict):
        return None, "json root is not an object"
    return payload, None


def explicit_stock_codes(text: str) -> set[str]:
    return set(STOCK_CODE_RE.findall(text))


def validate_payload(payload: dict[str, Any], *, source_text: str = "") -> list[str]:
    failures: list[str] = []
    keys = set(payload)
    required = set(REQUIRED_KEYS)
    if keys != required:
        missing = sorted(required - keys)
        extra = sorted(keys - required)
        if missing:
            failures.append(f"missing keys: {','.join(missing)}")
        if extra:
            failures.append(f"extra keys: {','.join(extra)}")
    if not isinstance(payload.get("category"), str) or not payload.get("category", "").strip():
        failures.append("category must be non-empty string")
    if not isinstance(payload.get("summary"), str) or not payload.get("summary", "").strip():
        failures.append("summary must be non-empty string")
    if not isinstance(payload.get("stock_codes"), list) or not all(isinstance(item, str) for item in payload.get("stock_codes", [])):
        failures.append("stock_codes must be array of strings")
    else:
        codes = payload["stock_codes"]
        if len(codes) != len(set(codes)):
            failures.append("stock_codes must be deduplicated")
        allowed = explicit_stock_codes(source_text)
        unexpected = sorted(set(codes) - allowed)
        if unexpected:
            failures.append(f"stock_codes not explicit in source: {','.join(unexpected)}")
    if not isinstance(payload.get("keywords"), list) or not all(isinstance(item, str) for item in payload.get("keywords", [])):
        failures.append("keywords must be array of strings")
    elif len(payload["keywords"]) > MAX_KEYWORDS:
        failures.append(f"keywords must contain at most {MAX_KEYWORDS} items")
    relevance = payload.get("relevance")
    if not isinstance(relevance, int) or isinstance(relevance, bool) or relevance < 1 or relevance > 5:
        failures.append("relevance must be integer from 1 to 5")
    if payload.get("sentiment") not in SENTIMENT_VALUES:
        failures.append("sentiment must be positive, neutral, or negative")
    return failures


def evaluate_output(output: str, *, source_text: str = "") -> dict[str, Any]:
    payload, error = extract_json_object(output)
    if error:
        return {"passed": False, "failures": [error], "payload": None}
    assert payload is not None
    failures = validate_payload(payload, source_text=source_text)
    return {"passed": not failures, "failures": failures, "payload": payload}


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate one 8B crawler JSON output")
    parser.add_argument("--output-file", required=True)
    parser.add_argument("--source-text", default="")
    args = parser.parse_args()
    result = evaluate_output(Path(args.output_file).read_text(encoding="utf-8"), source_text=args.source_text)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
