#!/usr/bin/env python3
"""Plan lightweight lifecycle governance actions for Rainevo wiki pages."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.scripts.entity_manifest import DEFAULT_OUTPUT as DEFAULT_MANIFEST
from skills.rainevo.scripts.entity_manifest import build_manifest
from skills.rainevo.wiki_manager._shared import WIKI_ROOT

STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo"
DEFAULT_OUTPUT = STATE_DIR / "lifecycle_report_latest.json"
DOMAIN_CHOICES = ("ai", "finance", "reading")


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def now_iso() -> str:
    return now_utc().isoformat()


def load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def resolve_workspace_path(path_text: str, *, wiki_root: Path = WIKI_ROOT) -> Path:
    path = Path(path_text)
    if path.is_absolute():
        return path
    # raw 相对路径 (ai/raw/...) 相对 macraw 根解析; compiled 相对 wiki_root 解析。
    macraw_root = wiki_root.parent / "macraw"
    candidates = [WORKSPACE_ROOT / path, macraw_root / path, wiki_root / path]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def age_days(path: Path, *, now: datetime | None = None) -> float | None:
    if not path.exists():
        return None
    current = now or now_utc()
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    return round((current - mtime).total_seconds() / 86400, 2)


def load_manifest_or_build(
    *,
    manifest_path: Path,
    domains: Sequence[str],
    wiki_root: Path = WIKI_ROOT,
) -> dict[str, Any]:
    payload = load_json(manifest_path)
    if payload.get("documents"):
        return payload
    return build_manifest(wiki_root=wiki_root, domains=domains, scope="all")


def compiled_state_stale_sources(*, wiki_root: Path = WIKI_ROOT, domains: Sequence[str] = DOMAIN_CHOICES) -> dict[str, dict[str, Any]]:
    stale: dict[str, dict[str, Any]] = {}
    state_root = wiki_root.parent / ".state"
    for domain in domains:
        path = state_root / f"compiled_state_{domain}.json"
        payload = load_json(path)
        sources = payload.get("sources")
        if not isinstance(sources, dict):
            continue
        for raw_ref, record in sources.items():
            if isinstance(record, dict) and record.get("stale") is True:
                stale[str(raw_ref)] = record
    return stale


def source_relation_index(manifest: dict[str, Any]) -> dict[str, set[str]]:
    derived: dict[str, set[str]] = defaultdict(set)
    source_id_to_names: dict[str, set[str]] = defaultdict(set)
    for entity in manifest.get("entities") or []:
        if not isinstance(entity, dict) or entity.get("kind") != "source":
            continue
        entity_id = str(entity.get("id") or "")
        source_name = str(entity.get("name") or "").strip()
        if source_name:
            source_id_to_names[entity_id].add(source_name)

    for relation in manifest.get("relations") or []:
        if not isinstance(relation, dict) or relation.get("type") != "derived_from":
            continue
        source = str(relation.get("source") or "")
        target = str(relation.get("target") or "")
        for source_name in source_id_to_names.get(target, set()):
            derived[source_name].add(source)
    return derived


def build_lifecycle_report(
    *,
    manifest_path: Path = DEFAULT_MANIFEST,
    wiki_root: Path = WIKI_ROOT,
    domains: Sequence[str] = DOMAIN_CHOICES,
    raw_stale_days: int = 90,
    compiled_stale_days: int = 60,
    action_limit: int = 50,
    current_time: datetime | None = None,
) -> dict[str, Any]:
    current_time = current_time or now_utc()
    manifest = load_manifest_or_build(manifest_path=manifest_path, domains=domains, wiki_root=wiki_root)
    derived = source_relation_index(manifest)
    stale_sources = compiled_state_stale_sources(wiki_root=wiki_root, domains=domains)

    actions: list[dict[str, Any]] = []
    stage_counts: Counter[str] = Counter()
    layer_counts: Counter[str] = Counter()

    for doc in manifest.get("documents") or []:
        if not isinstance(doc, dict):
            continue
        domain = str(doc.get("domain") or "")
        if domain not in domains:
            continue
        rel_path = str(doc.get("path") or "")
        layer = str(doc.get("layer") or "")
        path = resolve_workspace_path(rel_path, wiki_root=wiki_root)
        days = age_days(path, now=current_time)
        layer_counts[layer] += 1

        if not path.exists():
            stage_counts["missing"] += 1
            actions.append(
                {
                    "priority": "P1",
                    "action": "remove_manifest_reference",
                    "path": rel_path,
                    "reason": "manifest document path no longer exists",
                }
            )
            continue

        if layer == "raw":
            if rel_path in stale_sources:
                stage_counts["state_stale"] += 1
                actions.append(
                    {
                        "priority": "P2",
                        "action": "review_stale_raw",
                        "path": rel_path,
                        "age_days": days,
                        "reason": "compiled_state marks unchanged source stale",
                    }
                )
            elif days is not None and days >= raw_stale_days and rel_path not in derived:
                stage_counts["raw_orphan_candidate"] += 1
                actions.append(
                    {
                        "priority": "P3",
                        "action": "review_raw_archive_candidate",
                        "path": rel_path,
                        "age_days": days,
                        "reason": f"raw older than {raw_stale_days} days and no derived_from relation found",
                    }
                )
            else:
                stage_counts["raw_active"] += 1
        elif layer == "compiled":
            status = str(doc.get("status") or "").lower()
            if status == "stale":
                stage_counts["compiled_stale"] += 1
                actions.append(
                    {
                        "priority": "P2",
                        "action": "refresh_compiled_page",
                        "path": rel_path,
                        "age_days": days,
                        "reason": "compiled frontmatter status is stale",
                    }
                )
            elif days is not None and days >= compiled_stale_days:
                stage_counts["compiled_review_candidate"] += 1
                actions.append(
                    {
                        "priority": "P3",
                        "action": "review_compiled_freshness",
                        "path": rel_path,
                        "age_days": days,
                        "reason": f"compiled older than {compiled_stale_days} days",
                    }
                )
            else:
                stage_counts["compiled_active"] += 1
        else:
            stage_counts["unknown_layer"] += 1

    priority_order = {"P1": 0, "P2": 1, "P3": 2}
    actions.sort(key=lambda item: (priority_order.get(str(item.get("priority")), 9), -float(item.get("age_days") or 0), item["path"]))
    limited_actions = actions[: max(0, action_limit)]
    return {
        "version": 1,
        "generated_at": current_time.isoformat(),
        "domains": list(domains),
        "thresholds": {
            "raw_stale_days": raw_stale_days,
            "compiled_stale_days": compiled_stale_days,
        },
        "stats": {
            "documents": sum(layer_counts.values()),
            "layers": dict(sorted(layer_counts.items())),
            "stages": dict(sorted(stage_counts.items())),
            "actions_total": len(actions),
            "actions_returned": len(limited_actions),
        },
        "actions": limited_actions,
    }


def write_report(report: dict[str, Any], output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return output


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Plan lightweight Rainevo lifecycle governance actions")
    parser.add_argument("--domain", choices=[*DOMAIN_CHOICES, "all"], default="all")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--raw-stale-days", type=int, default=90)
    parser.add_argument("--compiled-stale-days", type=int, default=60)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    domains = DOMAIN_CHOICES if args.domain == "all" else (args.domain,)
    manifest_path = args.manifest.expanduser()
    output = args.output.expanduser()
    if not manifest_path.is_absolute():
        manifest_path = WORKSPACE_ROOT / manifest_path
    if not output.is_absolute():
        output = WORKSPACE_ROOT / output

    report = build_lifecycle_report(
        manifest_path=manifest_path,
        domains=domains,
        raw_stale_days=max(0, args.raw_stale_days),
        compiled_stale_days=max(0, args.compiled_stale_days),
        action_limit=max(0, args.limit),
    )
    if args.write_report:
        write_report(report, output)
    if args.json:
        print(json.dumps({**report, "output": str(output) if args.write_report else ""}, ensure_ascii=False, indent=2))
    else:
        action = "WROTE" if args.write_report else "DRY-RUN"
        stats = report["stats"]
        print(
            f"{action} documents={stats['documents']} actions={stats['actions_total']} "
            f"returned={stats['actions_returned']} output={output}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
