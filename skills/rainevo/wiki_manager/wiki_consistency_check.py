from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .core import DomainConfig, load_markdown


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
    raw_set = {str(path) for path in ctx.raw_files}
    for path in ctx.compiled_files:
        frontmatter, _body = load_markdown(path)
        if frontmatter.get("page_kind") != "canonical_stock":
            continue
        provenance = frontmatter.get("provenance")
        raw_files: list[Any] = []
        if isinstance(provenance, dict):
            raw_files = list(provenance.get("raw_files") or [])
        missing = [raw for raw in raw_files if str(raw) not in raw_set and not Path(str(raw)).exists()]
        if missing:
            result.errors += 1
            result.checks.append(CheckItem("canonical_stock_raw_files", "fail", ",".join(map(str, missing))))
            return
    result.checks.append(CheckItem("canonical_stock_raw_files", "pass"))
