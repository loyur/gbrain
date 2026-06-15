from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .core import get_domain_config, load_markdown

GENERATED_INDEX_NAMES = {"index.md", "_index.md", "hot.md", "log.md"}


def _iter_compiled_paths(domain: str) -> list[Path]:
    config = get_domain_config(domain)
    root = Path(config.compiled_dir)
    if not root.exists():
        return []
    return [
        path
        for path in sorted(root.rglob("*.md"))
        if path.name not in GENERATED_INDEX_NAMES
    ]


def audit_compiled_paths(paths_by_domain: dict[str, Iterable[Path]], sample_limit: int = 20) -> dict:
    issues: list[dict] = []
    samples: list[dict] = []
    review_paths: set[str] = set()
    for domain, paths in paths_by_domain.items():
        for path in paths:
            frontmatter, body = load_markdown(Path(path))
            page_issues: list[dict] = []
            if frontmatter.get("page_kind") == "canonical_stock" and (
                "## 摘要" not in body or ("## 来源" not in body and "## 资料来源" not in body)
            ):
                page_issues.append({"type": "missing_required_section", "path": str(path), "domain": domain})
            provenance = frontmatter.get("provenance") if isinstance(frontmatter.get("provenance"), dict) else {}
            raw_files = provenance.get("raw_files") or []
            if frontmatter.get("page_kind") == "canonical_stock" and raw_files and "source:" not in body.lower():
                page_issues.append({"type": "canonical_missing_source_anchor", "path": str(path), "domain": domain})
            if page_issues:
                review_paths.add(str(path))
                if len(samples) < sample_limit:
                    samples.append({"path": str(path), "issues": [issue["type"] for issue in page_issues]})
                issues.extend(page_issues)
    return {
        "ok": not issues,
        "issues": issues,
        "samples": samples,
        "summary": {"review_candidates": len(review_paths)},
    }
