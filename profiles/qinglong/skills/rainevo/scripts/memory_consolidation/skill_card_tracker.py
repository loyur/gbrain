#!/usr/bin/env python3
"""Track Skill Card Avoid/Check/Risk entry versions, hits, and degradation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
for _path in (str(_WORKSPACE_ROOT), str(_SCRIPT_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from skills.rainevo.scripts.memory_consolidation.interface_paths import (  # noqa: E402
    get_skill_archives_dir,
    get_skill_card_state_path,
)

LOCAL_TZ = ZoneInfo("Asia/Shanghai")
FIELDS = ("Avoid", "Check", "Risk")
FIELD_HEADINGS = {
    "Avoid": re.compile(r"^##\s*.*Avoid", re.IGNORECASE),
    "Check": re.compile(r"^##\s*.*Check", re.IGNORECASE),
    "Risk": re.compile(r"^##\s*.*Risk", re.IGNORECASE),
}
DEFAULT_SKILLS = [
    "ai-wiki",
    "coding-agent",
    "daily-review",
    "dayinxisheng",
    "dxwx",
    "rainevo",
    "xingxuan",
]


def now_iso() -> str:
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None


def normalize_text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def slugify(value: str, max_len: int = 48) -> str:
    text = normalize_text(value).lower()
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", text, flags=re.IGNORECASE).strip("_")
    if not text:
        text = hashlib.sha1(value.encode("utf-8")).hexdigest()[:10]
    return text[:max_len].strip("_") or "entry"


def sha256_text(value: str) -> str:
    return "sha256:" + hashlib.sha256(normalize_text(value).encode("utf-8")).hexdigest()


def skills_root() -> Path:
    return _WORKSPACE_ROOT / "skills"


def skill_path(skill: str) -> Path:
    return skills_root() / skill / "SKILL.md"


def discover_skills() -> list[str]:
    found = []
    for path in sorted(skills_root().glob("*/SKILL.md")):
        rel = path.parent.name
        if rel.startswith(("lark-", "zsxq-")):
            continue
        if any(FIELD_HEADINGS[field].search(path.read_text(encoding="utf-8", errors="ignore")) for field in FIELDS):
            found.append(rel)
    return found or DEFAULT_SKILLS


def extract_bullet_content(line: str) -> str | None:
    stripped = line.strip()
    if not stripped.startswith(("- ", "* ")):
        return None
    if stripped.startswith("- [") or stripped.startswith("* ["):
        stripped = re.sub(r"^[-*]\s*\[[ xX]\]\s*", "", stripped)
    else:
        stripped = stripped[2:].strip()
    stripped = re.sub(r"\s*\[id:\s*[^\]]+\]\s*$", "", stripped, flags=re.IGNORECASE).strip()
    return stripped or None


def parse_skill_entries(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    entries: list[dict[str, str]] = []
    current_field: str | None = None
    in_history = False
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if re.match(r"^##\s*.*(历史|History|Archive)", line, re.IGNORECASE):
            in_history = True
        if line.startswith("## ") and not re.match(r"^##\s*.*(历史|History|Archive)", line, re.IGNORECASE):
            in_history = False
        matched = None
        for field, pattern in FIELD_HEADINGS.items():
            if pattern.search(line):
                matched = field
                break
        if matched:
            current_field = matched
            in_history = False
            continue
        if line.startswith("## ") and matched is None:
            current_field = None
        if not current_field or in_history:
            continue
        content = extract_bullet_content(line)
        if content:
            entries.append({"field": current_field, "content": content})
    return entries


def make_entry_id(field: str, content: str, used: set[str]) -> str:
    base = f"{field.lower()}_{slugify(content)}"
    entry_id = base
    suffix = 2
    while entry_id in used:
        entry_id = f"{base}_{suffix}"
        suffix += 1
    used.add(entry_id)
    return entry_id


def empty_state() -> dict[str, Any]:
    return {"version": 1, "updated_at": now_iso(), "skills": {}}


def load_state(path: Path | None = None) -> dict[str, Any]:
    state_path = path or get_skill_card_state_path()
    if not state_path.exists():
        return empty_state()
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return empty_state()
    if "skills" not in data:
        # tolerate the design-report's per-skill top-level shape by wrapping it
        data = {"version": 1, "updated_at": now_iso(), "skills": data}
    return data


def save_state(state: dict[str, Any], path: Path | None = None) -> Path:
    state_path = path or get_skill_card_state_path()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = now_iso()
    # Public file shape is a top-level skill map, matching the validation gate:
    # {"dxwx": {"entries": [...]}, ...}. load_state() wraps it internally.
    public_state = state.get("skills", state)
    state_path.write_text(json.dumps(public_state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return state_path


def init_state(skills: Iterable[str] | None = None, *, state_path: Path | None = None, preserve_hits: bool = True) -> dict[str, Any]:
    existing = load_state(state_path) if preserve_hits else empty_state()
    state = empty_state()
    target_skills = list(skills or DEFAULT_SKILLS)
    created_at = now_iso()
    for skill in target_skills:
        path = skill_path(skill)
        parsed = parse_skill_entries(path)
        old_entries = {e.get("content_hash"): e for e in existing.get("skills", {}).get(skill, {}).get("entries", [])}
        used: set[str] = set()
        entries = []
        for item in parsed:
            content = item["content"]
            digest = sha256_text(content)
            old = old_entries.get(digest, {})
            entry_id = old.get("id") or make_entry_id(item["field"], content, used)
            used.add(entry_id)
            entries.append(
                {
                    "id": entry_id,
                    "content_hash": digest,
                    "content": content,
                    "field": item["field"],
                    "created": old.get("created") or created_at,
                    "last_hit": old.get("last_hit"),
                    "hit_count": int(old.get("hit_count") or 0),
                    "status": old.get("status") or "active",
                }
            )
        state["skills"][skill] = {
            "skill": skill,
            "skill_path": str(path),
            "version": 1,
            "last_scanned": created_at,
            "entries": entries,
        }
    save_state(state, state_path)
    return state


def find_entry(state: dict[str, Any], skill: str, entry_id: str) -> dict[str, Any] | None:
    for entry in state.get("skills", {}).get(skill, {}).get("entries", []):
        if entry.get("id") == entry_id:
            return entry
    return None


def record_hit(skill: str, entry_id: str, *, state_path: Path | None = None) -> dict[str, Any]:
    state = load_state(state_path)
    entry = find_entry(state, skill, entry_id)
    if entry is None:
        raise KeyError(f"unknown skill entry: {skill}/{entry_id}")
    entry["hit_count"] = int(entry.get("hit_count") or 0) + 1
    entry["last_hit"] = now_iso()
    entry["status"] = "active"
    save_state(state, state_path)
    return {"ok": True, "skill": skill, "id": entry_id, "hit_count": entry["hit_count"], "last_hit": entry["last_hit"]}


def degradation_actions(
    state: dict[str, Any],
    *,
    stale_days: int = 90,
    archive_days: int = 180,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    current = now or datetime.now(LOCAL_TZ)
    actions: list[dict[str, Any]] = []
    for skill, skill_state in state.get("skills", {}).items():
        for entry in skill_state.get("entries", []):
            if entry.get("status") == "archived":
                continue
            basis = parse_dt(entry.get("last_hit")) or parse_dt(entry.get("created")) or current
            if basis.tzinfo is None:
                basis = basis.replace(tzinfo=LOCAL_TZ)
            days = (current - basis.astimezone(LOCAL_TZ)).days
            action = None
            if days >= archive_days:
                action = "archive"
            elif days >= stale_days:
                action = "stale"
            if action:
                actions.append({"skill": skill, "id": entry.get("id"), "field": entry.get("field"), "content": entry.get("content"), "days": days, "action": action})
    return actions


def replace_skill_entry_line(text: str, content: str, replacement: str | None) -> str:
    lines = text.splitlines()
    out = []
    removed = False
    needle = normalize_text(content)
    for line in lines:
        bullet = extract_bullet_content(line)
        if bullet and normalize_text(bullet) == needle and not removed:
            if replacement is not None:
                out.append(replacement)
            removed = True
        else:
            out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def append_history(text: str, entries: list[dict[str, Any]], *, label: str = "stale") -> str:
    if not entries:
        return text
    if "## 📦 历史条目" not in text:
        text = text.rstrip() + "\n\n## 📦 历史条目\n\n"
    addition = []
    for entry in entries:
        addition.append(f"- [{entry.get('field')}] {entry.get('content')}（{label}: {now_iso()}）")
    return text.rstrip() + "\n" + "\n".join(addition) + "\n"


def apply_prune(
    *,
    state_path: Path | None = None,
    stale_days: int = 90,
    archive_days: int = 180,
    apply_files: bool = True,
) -> dict[str, Any]:
    state = load_state(state_path)
    actions = degradation_actions(state, stale_days=stale_days, archive_days=archive_days)
    by_skill: dict[str, list[dict[str, Any]]] = {}
    for action in actions:
        by_skill.setdefault(action["skill"], []).append(action)

    archive_dir = get_skill_archives_dir()
    archive_dir.mkdir(parents=True, exist_ok=True)
    for skill, items in by_skill.items():
        text_path = skill_path(skill)
        text = text_path.read_text(encoding="utf-8") if text_path.exists() else ""
        stale_items = []
        archived_items = []
        for action in items:
            entry = find_entry(state, skill, action["id"])
            if entry is None:
                continue
            if action["action"] == "stale":
                entry["status"] = "stale"
                stale_items.append(entry)
                if apply_files and text:
                    text = replace_skill_entry_line(text, entry.get("content", ""), None)
            elif action["action"] == "archive":
                entry["status"] = "archived"
                entry["archived_at"] = now_iso()
                archived_items.append(entry)
                if apply_files and text:
                    text = replace_skill_entry_line(text, entry.get("content", ""), None)
        if apply_files and text_path.exists():
            text = append_history(text, stale_items, label="stale")
            text_path.write_text(text, encoding="utf-8")
        if archived_items:
            archive_path = archive_dir / f"{skill}.jsonl"
            with archive_path.open("a", encoding="utf-8") as handle:
                for entry in archived_items:
                    handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    save_state(state, state_path)
    return {"ok": True, "actions": actions, "count": len(actions)}


def print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Track Skill Card versions, hits, and degradation")
    sub = parser.add_subparsers(dest="command")

    init = sub.add_parser("init", help="scan SKILL.md Avoid/Check/Risk sections into state JSON")
    init.add_argument("--skill", action="append", help="skill name; repeatable; defaults to 7 core skills")
    init.add_argument("--discover", action="store_true", help="discover non-lark/zsxq skills with A/C/R sections")
    init.add_argument("--no-preserve", action="store_true", help="discard previous hit counters")

    hit = sub.add_parser("hit", help="record a skill-card entry hit")
    hit.add_argument("--skill", required=True)
    hit.add_argument("--id", required=True, dest="entry_id")

    check = sub.add_parser("check", help="show entries that should become stale or archived")
    check.add_argument("--stale-days", type=int, default=int(os.environ.get("SKILL_CARD_STALE_DAYS", "90")))
    check.add_argument("--archive-days", type=int, default=int(os.environ.get("SKILL_CARD_ARCHIVE_DAYS", "180")))

    prune = sub.add_parser("prune", help="apply stale/archive degradation")
    prune.add_argument("--stale-days", type=int, default=int(os.environ.get("SKILL_CARD_STALE_DAYS", "90")))
    prune.add_argument("--archive-days", type=int, default=int(os.environ.get("SKILL_CARD_ARCHIVE_DAYS", "180")))
    prune.add_argument("--state-only", action="store_true", help="do not edit SKILL.md/archive files")

    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            skills = args.skill or (discover_skills() if args.discover else DEFAULT_SKILLS)
            state = init_state(skills, preserve_hits=not args.no_preserve)
            print_json({"ok": True, "path": str(get_skill_card_state_path()), "skills": len(state["skills"]), "total_entries": sum(len(v["entries"]) for v in state["skills"].values())})
            return 0
        if args.command == "hit":
            print_json(record_hit(args.skill, args.entry_id))
            return 0
        if args.command == "check":
            state = load_state()
            print_json({"ok": True, "actions": degradation_actions(state, stale_days=args.stale_days, archive_days=args.archive_days)})
            return 0
        if args.command == "prune":
            print_json(apply_prune(stale_days=args.stale_days, archive_days=args.archive_days, apply_files=not args.state_only))
            return 0
        parser.print_help()
        return 0
    except Exception as exc:
        print_json({"ok": False, "error": str(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
