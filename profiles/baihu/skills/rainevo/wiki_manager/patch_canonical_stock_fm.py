#!/usr/bin/env python3
"""
Backfill canonical stock pages with missing stock_code, stock_name, provenance fields.

Strategy: parse frontmatter with yaml, modify, re-serialize with yaml.
Cleaner approach: uses yaml round-trip via data-only manipulation.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

# ── Config ────────────────────────────────────────────────────────────────

COMPILED_DIR = Path("skills/rainevo/memory/MacClaw/finance/compiled/个股分析")
RAW_DIR = Path("skills/rainevo/memory/MacClaw/finance/raw/个股分析")
WIKI_ROOT = Path("skills/rainevo/memory/MacClaw")

STOCK_FILENAME_RE = re.compile(
    r"^(?:(?P<code_full>\d{5,6}\.(?:SZ|SH|BJ|HK))|(?P<prefix>bj|sz|sh|hk)(?P<code_partial>\d{5,6}))-(?P<name>.+?)\.md$",
    re.IGNORECASE,
)

RAW_FILENAME_RE = re.compile(
    r"^(?:(?P<code>\d{5,6})\.(?P<exchange>SZ|SH|BJ|HK)|(?P<prefix>sz|sh|bj|hk)(?P<code2>\d{5,6}))-(?P<name>.+?)(?:\.from_sources)?\.md$",
    re.IGNORECASE,
)


def raw_code_to_standard(raw_stem):
    m = RAW_FILENAME_RE.match(raw_stem)
    if not m:
        return None
    if m.group("code") and m.group("exchange"):
        return f"{m.group('code')}.{m.group('exchange').upper()}"
    elif m.group("code2") and m.group("prefix"):
        return f"{m.group('code2')}.{m.group('prefix').upper()}"
    return None


def find_raw_files_for_code(code):
    matched = []
    for p in sorted(RAW_DIR.rglob("*.md")):
        c = raw_code_to_standard(p.stem)
        if c == code:
            rel = p.relative_to(WIKI_ROOT)
            matched.append(str(rel))
    return matched


def compute_source_hashes(raw_file_paths):
    hashes = {}
    for rf in raw_file_paths:
        rp = WIKI_ROOT / rf
        if rp.exists():
            hashes[rf] = hashlib.sha256(rp.read_bytes()).hexdigest()
    return hashes


def patch_page(path, dry_run=True):
    text = path.read_text("utf-8")
    if not text.startswith("---\n"):
        return {"path": str(path), "status": "skip", "reason": "no frontmatter"}

    try:
        fm, body = _parse_frontmatter(text)
    except Exception:
        return {"path": str(path), "status": "skip", "reason": "parse failed"}

    if fm.get("page_kind") != "canonical_stock":
        return {"path": str(path), "status": "skip", "reason": "not canonical_stock"}

    m = STOCK_FILENAME_RE.match(path.name)
    if not m:
        return {"path": str(path), "status": "skip", "reason": f"filename mismatch: {path.name}"}

    # Support both "XXXXXX.SZ-name" and "szXXXXXX-name" filename formats
    code = m.group("code_full") or (f"{m.group('code_partial')}.{m.group('prefix').upper()}") if m.group("prefix") else ""
    name = m.group("name").strip()
    changes = {}

    # stock_code, stock_name
    if not _has(fm, "stock_code"):
        fm["stock_code"] = code
        changes["stock_code"] = code
    if not _has(fm, "stock_name"):
        fm["stock_name"] = name
        changes["stock_name"] = name

    # provenance
    prov = fm.get("provenance", {})
    if isinstance(prov, str):
        prov = {}
    prov_changed = False

    if not _has(prov, "page_kind"):
        prov["page_kind"] = "canonical_stock"
        prov_changed = True

    if not _has(prov, "raw_files"):
        raw_files = find_raw_files_for_code(code)
        if raw_files:
            prov["raw_files"] = raw_files
            prov_changed = True
        else:
            # fallback: derive from existing raw_file
            existing_raw = str(prov.get("raw_file") or "")
            if existing_raw:
                prov["raw_files"] = [existing_raw]
                prov_changed = True

    if not _has(prov, "source_count"):
        rf = prov.get("raw_files", [])
        if isinstance(rf, list):
            prov["source_count"] = len(rf)
        else:
            prov["source_count"] = 1
        prov_changed = True

    if not _has(prov, "source_hashes"):
        rf = prov.get("raw_files", [])
        if isinstance(rf, list) and rf:
            hashes = compute_source_hashes(rf)
            if hashes:
                prov["source_hashes"] = hashes
                prov_changed = True

    if prov_changed:
        fm["provenance"] = prov
        changes["provenance"] = f"(updated: {json.dumps(prov, ensure_ascii=False)})"

    if not changes:
        return {"path": str(path), "status": "ok", "reason": "no changes"}

    if dry_run:
        return {"path": str(path), "status": "would_patch", "changes": list(changes.keys())}

    # Write back using yaml dump
    fm_lines = yaml.dump(fm, allow_unicode=True, default_flow_style=False, sort_keys=False, width=4096).strip().split("\n")
    
    # Write provenance as flow-style (JSON-like) not block style
    # Rebuild the frontmatter - find provenance and replace its block value with compact JSON
    new_fm_lines = []
    in_provenance_block = False
    for line in fm_lines:
        stripped = line.rstrip()
        if stripped == "provenance:" and in_provenance_block:
            # This shouldn't happen but just in case
            in_provenance_block = False
        if stripped.startswith("provenance:"):
            in_provenance_block = True
            if prov_changed:
                prov_json = json.dumps(prov, ensure_ascii=False, sort_keys=True)
                new_fm_lines.append(f"provenance: {prov_json}")
            else:
                new_fm_lines.append(stripped)
        elif in_provenance_block:
            if stripped and not stripped.startswith(" "):
                in_provenance_block = False
                new_fm_lines.append(stripped)
            # skip block-style provenance values
        else:
            new_fm_lines.append(stripped)
    
    # Ensure stock_code and stock_name are present (yaml.dump may have them already)
    seen_keys = set()
    seen_code = False
    seen_name = False
    final_lines = []
    for line in new_fm_lines:
        stripped = line.rstrip()
        if stripped.startswith("stock_code:") or stripped == f"stock_code: {code}":
            seen_code = True
        if stripped.startswith("stock_name:") or stripped == f"stock_name: {name}":
            seen_name = True
        final_lines.append(stripped)
    
    # If yaml.dump didn't include them (because they were added to dict but yaml may not output in order)
    # They should be there since we set them in fm dict... Let me just trust yaml.dump.
    
    new_fm_text = "\n".join(final_lines)
    
    # Safety check
    for key in ("stock_code", "stock_name"):
        if f"{key}:" not in new_fm_text:
            # Insert before the next-real key after page_kind
            new_fm_text += f"\n{key}: \"{code if key == 'stock_code' else name}\""
    
    full_text = f"---\n{new_fm_text}\n---{body}"
    path.write_text(full_text, "utf-8")
    return {"path": str(path), "status": "patched", "changes": list(changes.keys())}


def _parse_frontmatter(text):
    parts = text.split("---", 2)
    fm = yaml.safe_load(parts[1]) or {}
    body = parts[2] if len(parts) > 2 else ""
    return fm, body


def _has(d, key):
    val = d.get(key)
    if val is None:
        return False
    if isinstance(val, (list, dict)):
        return len(val) > 0
    if isinstance(val, str):
        return bool(val.strip())
    return True


# ── Main ──────────────────────────────────────────────────────────────────

dry_run = "--dry-run" in sys.argv or "-n" in sys.argv
force = "--force" in sys.argv
print(f"{'DRY RUN (--dry-run to confirm)' if dry_run else 'LIVE'}")

ok = would_patch = patched = skip = 0
for p in sorted(COMPILED_DIR.rglob("*.md")):
    if p.name in {"index.md", "_index.md", "log.md", "hot.md"}:
        continue
    res = patch_page(p, dry_run=dry_run)
    s = res["status"]
    if s == "skip":
        continue
    if s == "ok":
        ok += 1
    elif s == "would_patch":
        would_patch += 1
    elif s == "patched":
        patched += 1

print(f"\nok={ok} would_patch={would_patch} patched={patched}")
