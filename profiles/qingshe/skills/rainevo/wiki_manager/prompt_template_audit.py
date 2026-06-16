#!/usr/bin/env python3
"""Audit rainevo wiki compile prompt templates."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

WORKSPACE_ROOT_CANDIDATE = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT_CANDIDATE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT_CANDIDATE))

from skills.rainevo.wiki_manager.core import AI_CATEGORIES, FINANCE_CATEGORIES, READING_CATEGORIES, WORKSPACE_ROOT

PROMPT_ROOT = Path(__file__).resolve().parent / "prompts"
DOMAIN_CATEGORIES = {
    "ai": tuple(AI_CATEGORIES),
    "finance": tuple(FINANCE_CATEGORIES),
    "reading": tuple(READING_CATEGORIES),
}
REQUIRED_DOMAIN_PLACEHOLDERS = ("{title}", "{category}", "{sources}", "{manual_notes}", "{raw_content}", "{analysis}")


# 模板路径规则参考 rules/wiki/compile_prompts.md
def _template_path(domain: str, category: str | None = None) -> Path:
    if category is None:
        return PROMPT_ROOT / f"{domain}.md"
    safe_category = str(category).replace("/", "_").replace("\\", "_").strip()
    return PROMPT_ROOT / domain / f"{safe_category}.md"


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _cron_context_seed_ok() -> bool:
    script = WORKSPACE_ROOT / "skills" / "rainevo" / "cron" / "wiki_pipeline.sh"
    text = _read_text(script)
    return "CONTEXT_SEED" in text and "--context-seed" in text and "templates/dispatch-seed-rainevo.md" in text


def audit_prompt_templates() -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    checked_domains = 0
    checked_categories = 0

    for domain, categories in DOMAIN_CATEGORIES.items():
        domain_path = _template_path(domain)
        domain_text = _read_text(domain_path)
        if not domain_text:
            issues.append({"level": "error", "type": "missing_domain_template", "domain": domain, "path": str(domain_path)})
            continue
        checked_domains += 1
        missing_placeholders = [item for item in REQUIRED_DOMAIN_PLACEHOLDERS if item not in domain_text]
        if missing_placeholders:
            issues.append({
                "level": "error",
                "type": "invalid_domain_template",
                "domain": domain,
                "path": str(domain_path),
                "missing_placeholders": missing_placeholders,
            })
        for category in categories:
            category_path = _template_path(domain, category)
            category_text = _read_text(category_path)
            if not category_text:
                issues.append({
                    "level": "error",
                    "type": "missing_category_template",
                    "domain": domain,
                    "category": category,
                    "path": str(category_path),
                })
                continue
            checked_categories += 1
            expected_heading = f"目录模板：{category}"
            if expected_heading not in category_text:
                issues.append({
                    "level": "error",
                    "type": "invalid_category_template",
                    "domain": domain,
                    "category": category,
                    "path": str(category_path),
                    "missing": expected_heading,
                })

    cron_ok = _cron_context_seed_ok()
    if not cron_ok:
        issues.append({
            "level": "error",
            "type": "cron_context_seed_missing",
            "path": str(WORKSPACE_ROOT / "skills" / "rainevo" / "cron" / "wiki_pipeline.sh"),
        })

    summary = {
        "checked_domain_templates": checked_domains,
        "checked_category_templates": checked_categories,
        "missing_domain_templates": sum(1 for item in issues if item["type"] == "missing_domain_template"),
        "invalid_domain_templates": sum(1 for item in issues if item["type"] == "invalid_domain_template"),
        "missing_category_templates": sum(1 for item in issues if item["type"] == "missing_category_template"),
        "invalid_category_templates": sum(1 for item in issues if item["type"] == "invalid_category_template"),
        "cron_context_seed_ok": cron_ok,
    }
    return {"ok": not issues, "summary": summary, "issues": issues}


def print_text(report: dict[str, Any]) -> None:
    summary = report["summary"]
    status = "OK" if report["ok"] else "FAIL"
    print(f"Wiki prompt template audit: {status}")
    print(f"- domain templates: {summary['checked_domain_templates']}")
    print(f"- category templates: {summary['checked_category_templates']}")
    print(f"- cron context seed: {'ok' if summary['cron_context_seed_ok'] else 'missing'}")
    for issue in report["issues"]:
        print(f"- {issue['level']}: {issue['type']} {issue.get('domain', '')} {issue.get('category', '')} {issue.get('path', '')}".strip())


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit rainevo wiki prompt template coverage")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    report = audit_prompt_templates()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print_text(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
