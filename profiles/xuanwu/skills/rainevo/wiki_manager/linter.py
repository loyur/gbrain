from __future__ import annotations

from typing import Any

from .core import DomainConfig, FRONTMATTER_KEYS, get_domain_config, load_markdown



def _lint_domain(config: DomainConfig) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    compiled_root = config.compiled_dir
    if not compiled_root.exists():
        issues.append({"path": str(compiled_root), "issue": "compiled root missing"})
        return {"domain": config.domain, "ok": False, "issues": issues}

    for path in sorted(compiled_root.rglob("*.md")):
        frontmatter, body = load_markdown(path)
        rel = path.relative_to(config.root_dir).as_posix()
        if path.name in {"index.md", "README.md", "log.md"}:
            required = [key for key in FRONTMATTER_KEYS if key != "category"]
            missing = [key for key in required if key not in frontmatter]
            if missing:
                issues.append({"path": rel, "issue": f"missing frontmatter: {', '.join(missing)}"})
            continue

        missing = [key for key in FRONTMATTER_KEYS if key not in frontmatter]
        if missing:
            issues.append({"path": rel, "issue": f"missing frontmatter: {', '.join(missing)}"})
        category = str(frontmatter.get("category") or "").strip()
        rel_parts = path.relative_to(compiled_root).parts
        if len(rel_parts) < 2:
            issues.append({"path": rel, "issue": "file not stored under category subdirectory"})
        else:
            folder = rel_parts[0]
            if category and folder != category:
                issues.append({"path": rel, "issue": f"category mismatch: fm={category} dir={folder}"})
        if not body.strip():
            issues.append({"path": rel, "issue": "empty body"})
        if "# " not in body:
            issues.append({"path": rel, "issue": "missing H1 title"})

    category_index_name = "README.md" if config.domain == "finance" else "index.md"
    for required in [
        config.root_index,
        config.root_log,
        compiled_root / "index.md",
        compiled_root / "log.md",
        *[(compiled_root / category / category_index_name) for category in config.categories],
    ]:
        if required.exists():
            continue
        issues.append({"path": str(required.relative_to(config.root_dir)), "issue": "missing expected index/log file"})

    return {"domain": config.domain, "ok": not issues, "issues": issues}



def lint_domain(config: DomainConfig) -> dict[str, Any]:
    return _lint_domain(config)



def lint_all() -> dict[str, Any]:
    results = {domain: _lint_domain(get_domain_config(domain)) for domain in ("ai", "finance")}
    return {"ok": all(item["ok"] for item in results.values()), "results": results}
