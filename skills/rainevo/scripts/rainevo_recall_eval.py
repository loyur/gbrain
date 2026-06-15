#!/usr/bin/env python3
"""Run lightweight Rainevo recall regression cases."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable, Sequence

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.scripts.active_recall import build_active_recall

DEFAULT_CASES = WORKSPACE_ROOT / "tests" / "fixtures" / "rainevo_recall_cases.jsonl"


def load_cases(path: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            case = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
        case.setdefault("id", f"case-{line_no}")
        case.setdefault("query", case.get("task", ""))
        case.setdefault("must_hit", [])
        case.setdefault("must_hit_any", [])
        case.setdefault("precision_terms", [])
        cases.append(case)
    return cases


def hit_text(hit: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("title", "source", "path", "slug", "excerpt", "content", "raw"):
        value = hit.get(key)
        if isinstance(value, str):
            parts.append(value)
        elif value is not None:
            parts.append(json.dumps(value, ensure_ascii=False, sort_keys=True))
    return "\n".join(parts).lower()


def packet_hits(packet: dict[str, Any]) -> list[dict[str, Any]]:
    hits = packet.get("hits", [])
    return [hit for hit in hits if isinstance(hit, dict)]


def term_present(term: str, hits: Sequence[dict[str, Any]]) -> bool:
    needle = term.lower()
    tokens = [token for token in needle.split() if token]
    for hit in hits:
        text = hit_text(hit)
        if needle in text:
            return True
        if len(tokens) > 1 and all(token in text for token in tokens):
            return True
    return False


def score_case(case: dict[str, Any], packet: dict[str, Any], *, k: int) -> dict[str, Any]:
    hits = packet_hits(packet)[:k]
    must_hit = [str(item) for item in case.get("must_hit", []) if str(item)]
    must_hit_any = [str(item) for item in case.get("must_hit_any", []) if str(item)]
    missing = [term for term in must_hit if not term_present(term, hits)]
    any_ok = not must_hit_any or any(term_present(term, hits) for term in must_hit_any)
    if not any_ok:
        missing.append(f"any({', '.join(must_hit_any)})")

    precision_terms = [str(item).lower() for item in case.get("precision_terms", []) if str(item)]
    relevant = 0
    if hits and precision_terms:
        for hit in hits:
            text = hit_text(hit)
            if any(term in text for term in precision_terms):
                relevant += 1
        precision = relevant / max(1, k)
    else:
        precision = 0.0

    return {
        "id": case["id"],
        "query": case["query"],
        "ok": not missing,
        "hit_count": len(hits),
        "missing": missing,
        "relevant": relevant,
        "precision_at_k": round(precision, 4),
    }


def run_eval(
    cases: Sequence[dict[str, Any]],
    *,
    k: int = 5,
    timeout: int = 12,
    runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    started = time.monotonic()
    for case in cases:
        packet = build_active_recall(
            str(case.get("query") or case.get("task") or ""),
            extra_queries=case.get("extra_queries"),
            limit=k,
            timeout=timeout,
            runner=runner,
        )
        results.append(score_case(case, packet, k=k))

    elapsed_ms = round((time.monotonic() - started) * 1000, 2)
    passed = sum(1 for result in results if result["ok"])
    avg_precision = (
        round(sum(result["precision_at_k"] for result in results) / len(results), 4)
        if results
        else 0.0
    )
    return {
        "ok": passed == len(results),
        "case_count": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "avg_precision_at_k": avg_precision,
        "elapsed_ms": elapsed_ms,
        "results": results,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Rainevo recall regression cases")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--timeout", type=int, default=12)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cases_path = args.cases.expanduser()
    if not cases_path.is_absolute():
        cases_path = WORKSPACE_ROOT / cases_path
    summary = run_eval(load_cases(cases_path), k=max(1, args.k), timeout=max(1, args.timeout))
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if summary["ok"] else "FAIL"
        print(
            f"{status} cases={summary['case_count']} passed={summary['passed']} "
            f"avg_precision@{max(1, args.k)}={summary['avg_precision_at_k']}"
        )
        for result in summary["results"]:
            if not result["ok"]:
                print(f"- {result['id']}: missing={result['missing']}")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
