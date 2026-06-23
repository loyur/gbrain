from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

STRUCTURAL_PAGE_NAMES = {
    "index.md",
    "_index.md",
    "README.md",
    "log.md",
    "hot.md",
    "市场热点索引.md",
    "sectors-daily-trending.md",
    "sectors-linkage-latest.md",
}

FORBIDDEN_MARKERS = {
    "generated_by: scripts/daily_info_append_raw.py": "generated_by_append_raw",
    "daily-info-raw:start": "daily_info_raw_marker",
    "cleanup_expired_wiki:": "cleanup_append_marker",
    "heuristic compile": "heuristic_text_marker",
}

LLM_FINAL_COMPILE_VALUES = {"llm", "xuanwu_llm"}
SCRIPT_FINAL_COMPILE_VALUES = {"script", "heuristic", "deterministic", "raw"}
REQUIRED_LLM_PROVENANCE = (
    "final_compile",
    "final_compiler_role",
    "llm_provider",
    "compiled_at",
)


def _extract_frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end < 0:
        return {}

    frontmatter: dict[str, str] = {}
    for raw_line in text[4:end].splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        frontmatter[key.strip().lower()] = value.strip().strip("'\"")
    return frontmatter


def _has_nested_provenance(text: str, key: str) -> bool:
    needle = f"{key}:"
    return any(line.strip().lower().startswith(needle) for line in text.splitlines())


def _nested_value(text: str, key: str) -> str:
    needle = f"{key}:"
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith(needle):
            return stripped.split(":", 1)[1].strip().strip("'\"")
    return ""


def _page_violations(path: Path, text: str) -> tuple[list[str], list[dict[str, Any]]]:
    frontmatter = _extract_frontmatter(text)
    lowered = text.lower()
    legacy: list[str] = []
    structured: list[dict[str, Any]] = []

    def add(code: str, detail: str) -> None:
        structured.append({"code": code, "detail": detail})

    for marker, code in FORBIDDEN_MARKERS.items():
        if marker.lower() in lowered:
            legacy.append(f"forbidden_marker:{marker}")
            add(code, marker)

    status = frontmatter.get("status", "").lower()
    if status in {"raw", "staged", "candidate"}:
        legacy.append(f"non_final_status:{status}")
        add("raw_status" if status == "raw" else "non_final_status", status)

    final_compile = (frontmatter.get("final_compile") or _nested_value(text, "final_compile")).lower()
    if final_compile in SCRIPT_FINAL_COMPILE_VALUES:
        legacy.append(f"script_final_compile:{final_compile}")
        add("non_llm_final_compile", final_compile)

    # Some pages keep provenance under a nested `provenance:` block. The simple
    # scanner accepts that shape by searching normalized frontmatter lines.
    missing = [
        key
        for key in REQUIRED_LLM_PROVENANCE
        if key not in frontmatter and not _has_nested_provenance(text, key)
    ]
    if final_compile and final_compile not in LLM_FINAL_COMPILE_VALUES:
        legacy.append(f"invalid_final_compile:{final_compile}")
        if final_compile not in SCRIPT_FINAL_COMPILE_VALUES:
            add("non_llm_final_compile", final_compile)
    if missing:
        detail = ",".join(missing)
        legacy.append("missing_llm_provenance:" + detail)
        add("missing_llm_finality", detail)

    return legacy, structured


def _iter_compiled_pages(root: Path) -> tuple[list[Path], int]:
    if not root.exists():
        return [], 0
    pages: list[Path] = []
    skipped_structural = 0
    for path in sorted(root.rglob("*.md")):
        if not path.is_file():
            continue
        if path.name in STRUCTURAL_PAGE_NAMES or "索引" in path.stem:
            skipped_structural += 1
            continue
        pages.append(path)
    return pages, skipped_structural


def scan_compiled_finality(
    compiled_roots: dict[str, Path] | list[Path] | tuple[Path, ...],
    *,
    since_ns: int | None = None,
    strict_all: bool = False,
) -> dict[str, Any]:
    if isinstance(compiled_roots, dict):
        roots = compiled_roots
    else:
        roots = {str(path): path for path in compiled_roots}

    findings: list[dict[str, Any]] = []
    violations_report: list[dict[str, Any]] = []
    scanned = 0
    skipped_structural = 0
    for domain, root in roots.items():
        pages, skipped = _iter_compiled_pages(Path(root))
        skipped_structural += skipped
        for path in pages:
            try:
                stat = path.stat()
            except OSError:
                continue
            if since_ns is not None and stat.st_mtime_ns < since_ns:
                continue
            scanned += 1
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                blocking = not strict_all
                findings.append({
                    "domain": domain,
                    "path": str(path),
                    "violations": ["unreadable_utf8"],
                })
                violations_report.append({
                    "domain": domain,
                    "path": str(path),
                    "code": "unreadable_utf8",
                    "detail": "unreadable_utf8",
                    "blocking": blocking,
                })
                continue
            legacy_violations, structured_violations = _page_violations(path, text)
            if legacy_violations:
                findings.append({
                    "domain": domain,
                    "path": str(path),
                    "violations": legacy_violations,
                })
                for item in structured_violations:
                    violations_report.append({
                        "domain": domain,
                        "path": str(path),
                        "code": item["code"],
                        "detail": item["detail"],
                        "blocking": not strict_all,
                    })

    return {
        "ok": not findings or strict_all,
        "strict_all": strict_all,
        "scanned": scanned,
        "skipped_structural": skipped_structural,
        "violation_count": len(findings),
        "blocking_count": 0 if strict_all else len(findings),
        "findings": findings,
        "violations": violations_report,
    }


# ---------------------------------------------------------------------------
# Standard domain → compiled root mapping (used by CLI and pipeline callers)
# ---------------------------------------------------------------------------

_DEFAULT_WORKSPACE = Path(__file__).resolve().parents[3]

DEFAULT_COMPILED_ROOTS: dict[str, Path] = {
    "finance": _DEFAULT_WORKSPACE / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "compiled",
    "ai": _DEFAULT_WORKSPACE / "skills" / "rainevo" / "memory" / "macwiki" / "ai" / "compiled",
    "reading": _DEFAULT_WORKSPACE / "skills" / "rainevo" / "memory" / "macwiki" / "reading" / "compiled",
}


def scan_domain(
    domain: str,
    *,
    root: Path | None = None,
    since_hours: float | None = None,
    strict_all: bool = False,
) -> dict[str, Any]:
    """Scan one domain's compiled directory.

    Convenience wrapper that resolves the default root when *root* is not
    provided.  Returns the standard ``scan_compiled_finality`` report.
    """
    if root is None:
        root = DEFAULT_COMPILED_ROOTS.get(domain)
    if root is None or not root.exists():
        return {
            "ok": True,
            "scanned": 0,
            "skipped_structural": 0,
            "violation_count": 0,
            "blocking_count": 0,
            "findings": [],
            "violations": [],
            "note": f"compiled root for domain '{domain}' does not exist",
        }

    since_ns: int | None = None
    if since_hours is not None and since_hours > 0:
        import time
        since_ns = int((time.time() - since_hours * 3600) * 1_000_000_000)

    return scan_compiled_finality(
        {domain: root},
        since_ns=since_ns,
        strict_all=strict_all,
    )


def _cli_main() -> int:
    parser = argparse.ArgumentParser(
        description="Scan compiled wiki pages for LLM finality provenance.",
    )
    parser.add_argument(
        "--domain",
        choices=("finance", "ai", "reading", "all"),
        default="all",
        help="Which domain to scan (default: all)",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Override compiled root path (single domain mode)",
    )
    parser.add_argument(
        "--since-hours",
        type=float,
        default=None,
        help="Only scan files modified within the last N hours",
    )
    parser.add_argument(
        "--strict-all",
        action="store_true",
        help="Report violations but do not mark as blocking (for historical scans)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit full JSON report on stdout",
    )
    args = parser.parse_args()

    if args.domain == "all":
        domains = ("finance", "ai", "reading")
    else:
        domains = (args.domain,)

    combined_roots: dict[str, Path] = {}
    for d in domains:
        root = args.root if args.domain != "all" and args.root else DEFAULT_COMPILED_ROOTS.get(d)
        if root and root.exists():
            combined_roots[d] = root

    since_ns: int | None = None
    if args.since_hours is not None and args.since_hours > 0:
        import time
        since_ns = int((time.time() - args.since_hours * 3600) * 1_000_000_000)

    report = scan_compiled_finality(
        combined_roots,
        since_ns=since_ns,
        strict_all=args.strict_all,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        ok_str = "PASS" if report["ok"] else "FAIL"
        print(f"finality.{ok_str} scanned={report['scanned']} blocking={report['blocking_count']} violations={report['violation_count']}")
        if report["findings"]:
            for f in report["findings"][:20]:
                print(f"  {f['domain']}: {f['path']}")
                for v in f.get("violations", []):
                    print(f"    - {v}")
            if len(report["findings"]) > 20:
                print(f"  ... and {len(report['findings']) - 20} more")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_cli_main())
