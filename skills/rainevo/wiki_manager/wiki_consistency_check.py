from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .core import DomainConfig, WIKI_ROOT, get_domain_config, load_markdown


@dataclass
class DomainContext:
    config: DomainConfig
    raw_files: list[Path]
    compiled_files: list[Path]
    state: dict | None = None


@dataclass
class CheckItem:
    name: str
    status: str
    message: str = ""


@dataclass
class CheckResult:
    domains: list[str]
    errors: int = 0
    warnings: int = 0
    checks: list[CheckItem] = field(default_factory=list)


def check_canonical_stock_pages(result: CheckResult, ctx: DomainContext) -> None:
    for path in ctx.compiled_files:
        frontmatter, body = load_markdown(path)
        if frontmatter.get("page_kind") != "canonical_stock":
            continue

        raw_refs = collect_raw_refs(frontmatter, body)
        if not raw_refs:
            result.warnings += 1
            result.checks.append(
                CheckItem("canonical_stock_raw_files", "warn", f"{path}: missing raw refs")
            )
            continue

        missing = [raw for raw in raw_refs if not raw_ref_exists(raw, ctx)]
        if missing:
            result.warnings += 1
            result.checks.append(CheckItem("canonical_stock_raw_files", "warn", ",".join(map(str, missing))))
            return

    result.checks.append(CheckItem("canonical_stock_raw_files", "pass"))


def collect_raw_refs(frontmatter: dict[str, Any], body: str) -> list[str]:
    refs: list[str] = []
    provenance = frontmatter.get("provenance")
    if isinstance(provenance, dict):
        refs.extend(coerce_path_refs(provenance.get("raw_files")))
        refs.extend(coerce_path_refs(provenance.get("raw_file")))
    refs.extend(coerce_path_refs(frontmatter.get("sources")))
    refs.extend(body_raw_file_refs(body))
    return dedupe(refs)


def coerce_path_refs(value: Any) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        if looks_like_markdown_path(text):
            return [text]
        return []
    if isinstance(value, (list, tuple, set)):
        refs: list[str] = []
        for item in value:
            if isinstance(item, str) and looks_like_markdown_path(item.strip()):
                refs.append(item.strip())
        return refs
    return []


def body_raw_file_refs(body: str) -> list[str]:
    refs: list[str] = []
    in_raw_files = False
    for raw_line in body.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if stripped == "raw_files:":
            in_raw_files = True
            continue
        if in_raw_files:
            if not line.startswith((" ", "\t")):
                break
            if stripped.startswith("- "):
                refs.extend(coerce_path_refs(stripped[2:]))
    return refs


def looks_like_markdown_path(text: str) -> bool:
    return text.endswith(".md") and "/" in text


def dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def raw_ref_exists(raw_ref: str, ctx: DomainContext) -> bool:
    path = Path(raw_ref).expanduser()
    candidates = [path]
    if not path.is_absolute():
        candidates.extend(
            [
                ctx.config.root_dir / path,
                ctx.config.root_dir.parent / path,
                WIKI_ROOT / path,
            ]
        )
    return any(candidate.exists() for candidate in candidates)


CHECKS = (check_canonical_stock_pages,)


def domain_names(domain: str) -> list[str]:
    return ["ai", "finance", "reading"] if domain == "all" else [domain]


def markdown_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(path for path in root.rglob("*.md") if path.is_file())


def run_consistency_check(domain: str) -> CheckResult:
    result = CheckResult(domains=domain_names(domain))
    for domain_name in result.domains:
        config = get_domain_config(domain_name)
        ctx = DomainContext(
            config=config,
            raw_files=markdown_files(config.raw_dir),
            compiled_files=markdown_files(config.compiled_dir),
        )
        for check in CHECKS:
            check(result, ctx)
    return result


def result_to_dict(result: CheckResult) -> dict[str, Any]:
    return {
        "ok": result.errors == 0,
        "domains": result.domains,
        "errors": result.errors,
        "warnings": result.warnings,
        "checks": [
            {"name": check.name, "status": check.status, "message": check.message}
            for check in result.checks
        ],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check Rainevo wiki consistency.")
    parser.add_argument("--domain", choices=["ai", "finance", "reading", "all"], default="all")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    result = run_consistency_check(args.domain)
    payload = result_to_dict(result)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if payload["ok"] else "FAIL"
        print(f"{status}: errors={result.errors} warnings={result.warnings}")
        for check in result.checks:
            suffix = f" {check.message}" if check.message else ""
            print(f"- {check.name}: {check.status}{suffix}")
    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
