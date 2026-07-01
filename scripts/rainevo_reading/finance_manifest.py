#!/usr/bin/env python3
"""Phase 0: Multi-domain wiki manifest compiler.

Scans wiki directories for all .md files, parses YAML frontmatter,
and writes state/rainevo_reading/${domain}_compiled_manifest.json.

Supports --domain argument: ai, finance, reading, raw, all (default: finance).

Path resolution (3-tier, 与 finance_industry_sweep.py 同型):
  1. env var: RAINEVO_{DOMAIN}_DIR（大写） — 精确覆盖
  2. state file: state/rainevo_reading/${domain}_paths.json 里的 ${domain}_dir key
  3. default: WORKSPACE_ROOT / "skills/rainevo/memory" / {base_path}
     - ai / finance / reading → macwiki/{domain}/
     - raw → macraw/{domain}/   （注：raw 不套 macwiki，直接在 macraw/ 下）

Usage:
    python3 finance_manifest.py                        # --domain finance (default)
    python3 finance_manifest.py --domain ai
    python3 finance_manifest.py --domain finance
    python3 finance_manifest.py --domain reading
    python3 finance_manifest.py --domain raw
    python3 finance_manifest.py --domain all           # ai + finance + reading (不含 raw)
    python3 finance_manifest.py --domain ai --json     # also print to stdout
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Domain config
# ---------------------------------------------------------------------------

DOMAIN_CONFIG: Dict[str, Dict[str, Any]] = {
    "ai": {
        "base_path": "macwiki/ai",
        "description": "AI wiki",
        "env_var": "RAINEVO_AI_DIR",
    },
    "finance": {
        "base_path": "macwiki/finance",
        "description": "Finance wiki",
        "env_var": "RAINEVO_MACWIKI_FINANCE_DIR",
        # 向后兼容旧 env var
        "env_var_fallback": "FINANCE_COMPILED_DIR",
    },
    "reading": {
        "base_path": "macwiki/reading",
        "description": "Reading wiki",
        "env_var": "RAINEVO_READING_DIR",
    },
    "raw": {
        "base_path": "macraw",
        "description": "Raw notes (macraw/)",
        "env_var": "RAINEVO_RAW_DIR",
    },
}

VALID_DOMAINS = list(DOMAIN_CONFIG.keys())
DOMAIN_SEQ = ["ai", "finance", "reading"]  # --domain all 扫描顺序

# ---------------------------------------------------------------------------
# Path helpers — 3-tier resolution (MEMORY 红线：不写死硬编码路径)
# ---------------------------------------------------------------------------
# Tier 1: env var — RAINEVO_{DOMAIN}_DIR（大写）
# Tier 2: state file — state/rainevo_reading/{domain}_paths.json 里的 {domain}_dir key
# Tier 3: default — WORKSPACE_ROOT / "skills/rainevo/memory" / {base_path}
#
# 参考：scripts/rainevo_reading/finance_industry_sweep.py 的 resolve_path() 实现风格。


def _find_workspace_root(start: Path) -> Path:
    """Find the Hermes home root from script location."""
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")


def _resolve_domain_dir(domain: str, default: Path, workspace_root: Path) -> Path:
    """三层 fallback 解析 domain 根目录。

    顺序：env var → state file → default。
    domain=='finance' 额外检查 FINANCE_COMPILED_DIR 向后兼容。
    """
    cfg = DOMAIN_CONFIG[domain]

    # Tier 1: env var
    for env_var in [cfg["env_var"]]:
        env_val = os.environ.get(env_var)
        if env_val:
            return Path(env_val).expanduser().resolve()
    # finance 向后兼容
    fallback_var = cfg.get("env_var_fallback")
    if fallback_var:
        env_val = os.environ.get(fallback_var)
        if env_val:
            return Path(env_val).expanduser().resolve()

    # Tier 2: state file
    state_file = workspace_root / "state" / "rainevo_reading" / f"{domain}_paths.json"
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            key = f"{domain}_dir"
            if isinstance(data, dict) and data.get(key):
                return Path(data[key]).expanduser().resolve()
        except (json.JSONDecodeError, OSError):
            pass

    # Tier 3: default
    return default


WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo_reading"


def _get_scan_dir(domain: str) -> Path:
    """Get the scan root directory for a domain."""
    cfg = DOMAIN_CONFIG[domain]
    base_path = cfg["base_path"]
    default = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / base_path
    return _resolve_domain_dir(domain, default, WORKSPACE_ROOT)


def _get_manifest_path(domain: str) -> Path:
    """Get the output manifest path for a domain."""
    return STATE_DIR / f"{domain}_compiled_manifest.json"


# ---------------------------------------------------------------------------
# Frontmatter parser
# ---------------------------------------------------------------------------

def _parse_frontmatter(text: str) -> Dict[str, Any]:
    """Parse YAML frontmatter from markdown, falling back to regex if needed.

    Returns empty dict if no valid frontmatter found.
    """
    if not text.startswith("---"):
        return {}

    end = text.find("---", 3)
    if end == -1:
        return {}

    yaml_block = text[3:end].strip()

    # Try yaml library first
    try:
        import yaml
        from datetime import date, datetime

        def _convert(obj: Any) -> Any:
            """Recursively convert non-serializable types (date, datetime) to string."""
            if isinstance(obj, (date, datetime)):
                return obj.isoformat()
            if isinstance(obj, dict):
                return {k: _convert(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_convert(v) for v in obj]
            return obj

        parsed = yaml.safe_load(yaml_block)
        if isinstance(parsed, dict):
            return _convert(parsed)
    except Exception:
        pass

    # Fallback: simple key: value regex
    result: Dict[str, Any] = {}
    for line in yaml_block.splitlines():
        m = re.match(r'^(\w[\w_]*)\s*:\s*(.+)$', line)
        if m:
            key = m.group(1).strip()
            val = m.group(2).strip().strip('"').strip("'")
            result[key] = val
    return result


# ---------------------------------------------------------------------------
# Manifest generation
# ---------------------------------------------------------------------------

def _get_mtime_size(path: Path) -> tuple[int, int]:
    """Get modification timestamp (unix) and file size in bytes."""
    stat = path.stat()
    return int(stat.st_mtime), stat.st_size


def extract_stock_info(category: str, filename: str) -> tuple[Optional[str], Optional[str]]:
    """Extract stock_code and stock_name from filename like '000831.SZ-中国稀土.md'."""
    if category != "个股分析":
        return None, None
    stem = filename.replace(".md", "")
    m = re.match(r'^(\d{6}\.(?:SH|SZ|BJ))-(.+)$', stem)
    if m:
        return m.group(1), m.group(2)
    return None, None


def build_manifest(domain: str) -> List[Dict[str, Any]]:
    """Scan domain directory and build manifest entries.

    扫描 {scan_dir} 下所有 .md 文件；
    跳过 index/log/hot/README 类元文件；类别取相对路径首段。
    """
    scan_dir = _get_scan_dir(domain)
    entries: List[Dict[str, Any]] = []

    if not scan_dir.exists():
        print(f"WARNING: {domain} dir not found: {scan_dir}", file=sys.stderr)
        return entries

    for md_path in sorted(scan_dir.rglob("*.md")):
        # Skip index.md, log.md, hot.md, README files
        if md_path.name in ("index.md", "log.md", "hot.md", "README.md"):
            continue
        # Skip files in directories that are purely meta
        rel = md_path.relative_to(scan_dir)
        parts = rel.parts

        # Determine category from parent dir name
        category = parts[0] if len(parts) >= 2 else "未分类"

        # Extract stock info (only relevant for finance)
        stock_code, stock_name = extract_stock_info(category, md_path.name)

        # Read file and parse frontmatter
        text = md_path.read_text(encoding="utf-8", errors="replace")
        fm = _parse_frontmatter(text)
        mtime, size = _get_mtime_size(md_path)

        # Extract fields from frontmatter
        title = fm.get("title", md_path.stem)
        fm_domain = fm.get("domain", domain)
        updated = fm.get("updated", "")
        created = fm.get("created", "")
        date = fm.get("date", "")
        tags = fm.get("tags", [])
        status = fm.get("status", "")
        confidence = fm.get("confidence", "")

        # Normalize tags to list
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.strip("[]").split(",") if t.strip()] if tags else []

        # Try to get stock_code/name from frontmatter if not from filename
        if fm.get("stock_code"):
            stock_code = fm["stock_code"]
        if fm.get("stock_name"):
            stock_name = fm["stock_name"]

        entry = {
            "path": str(rel),
            "category": category,
            "title": title,
            "domain": fm_domain,
            "updated": str(updated) if updated else "",
            "created": str(created) if created else "",
            "date": str(date) if date else "",
            "stock_code": str(stock_code) if stock_code else None,
            "stock_name": str(stock_name) if stock_name else None,
            "tags": tags,
            "status": str(status) if status else "",
            "confidence": str(confidence) if confidence else "",
            "mtime": mtime,
            "size": size,
        }
        entries.append(entry)

    return entries


def build_and_write_manifest(domain: str, print_json: bool = False) -> int:
    """Build manifest for one domain and write to state file. Returns entry count."""
    entries = build_manifest(domain)
    manifest_path = _get_manifest_path(domain)

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    manifest_data = {
        "domain": domain,
        "generated_at": datetime.now().isoformat(),
        "count": len(entries),
        "entries": entries,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Manifest written: {manifest_path} ({len(entries)} entries)", file=sys.stderr)

    if print_json:
        print(json.dumps(manifest_data, ensure_ascii=False, indent=2))

    return len(entries)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate multi-domain wiki compiled manifest")
    parser.add_argument(
        "--domain",
        choices=VALID_DOMAINS + ["all"],
        default="finance",
        help="Domain to scan (default: finance). 'all' scans ai, finance, reading.",
    )
    parser.add_argument("--json", action="store_true", help="Output manifest to stdout")
    args = parser.parse_args()

    if args.domain == "all":
        for domain in DOMAIN_SEQ:
            build_and_write_manifest(domain, print_json=args.json)
    else:
        build_and_write_manifest(args.domain, print_json=args.json)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
