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
            if frontmatter.get("page_kind") == "canonical_stock":
                # 必备 section：接受 V3 模板(## 一、~五、 + ## 来源锚点) 或旧模板(## 摘要 + ## 来源/资料来源)
                # V3 模板 2026-06-12 生效（prompts/finance/个股分析.md），audit 标准 2026-06-30 同步对齐
                has_v3 = "## 一、" in body and "## 来源锚点" in body
                has_legacy = "## 摘要" in body and ("## 来源" in body or "## 资料来源" in body)
                if not has_v3 and not has_legacy:
                    page_issues.append({"type": "missing_required_section", "path": str(path), "domain": domain})
            provenance = frontmatter.get("provenance") if isinstance(frontmatter.get("provenance"), dict) else {}
            raw_files = provenance.get("raw_files") or []
            # source 锚点：接受 V3 的 ## 来源锚点 章节 或 旧的 source: 行
            if frontmatter.get("page_kind") == "canonical_stock" and raw_files:
                body_lower = body.lower()
                if "## 来源锚点" not in body and "source:" not in body_lower and "## 来源" not in body:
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
