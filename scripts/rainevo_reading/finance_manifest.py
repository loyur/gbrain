#!/usr/bin/env python3
"""Phase 0: Scan macwiki finance/ and output JSON manifest.

Scans the macwiki finance directory for all .md files,
parses YAML frontmatter, and writes state/rainevo_reading/finance_compiled_manifest.json.

Path resolution (3-tier, 与 finance_industry_sweep.py 同型):
  1. env var: RAINEVO_MACWIKI_FINANCE_DIR（首选） / FINANCE_COMPILED_DIR（向后兼容）
  2. state file: state/rainevo_reading/finance_paths.json 里的 finance_dir key
  3. default: WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/finance"（不含 /compiled）

Usage:
    python3 finance_manifest.py                 # write to state file
    python3 finance_manifest.py --json          # write to state AND print to stdout
    python3 finance_manifest.py --json | head   # pipe to other tools
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Path helpers — 3-tier resolution (MEMORY 红线：不写死硬编码路径)
# ---------------------------------------------------------------------------
# Tier 1: env var — RAINEVO_MACWIKI_FINANCE_DIR（首选）/ FINANCE_COMPILED_DIR（向后兼容）
# Tier 2: state file — state/rainevo_reading/finance_paths.json 里的 finance_dir key
# Tier 3: default — WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/finance"（不含 /compiled 后缀；
#         历史上 finance/compiled/ 子目录结构已被撤销，实际内容直接落在 finance/ 一级目录下）
#
# 参考：scripts/rainevo_reading/finance_industry_sweep.py 的 resolve_path() 实现风格。


def _find_workspace_root(start: Path) -> Path:
    """Find the Hermes home root from script location."""
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")


def _resolve_finance_dir(default: Path) -> Path:
    """三层 fallback 解析 finance 根目录。

    顺序：env var (RAINEVO_MACWIKI_FINANCE_DIR / FINANCE_COMPILED_DIR) → state file → default。
    向后兼容：env var 设成 finance/compiled 也接受（让旧配置不爆）；脚本按 env var 字面值扫描。
    """
    # Tier 1: env var
    for env_var in ("RAINEVO_MACWIKI_FINANCE_DIR", "FINANCE_COMPILED_DIR"):
        env_val = os.environ.get(env_var)
        if env_val:
            return Path(env_val).expanduser().resolve()

    # Tier 2: state file (与 finance_industry_sweep.py 同型)
    state_file = WORKSPACE_ROOT / "state" / "rainevo_reading" / "finance_paths.json"
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("finance_dir"):
                return Path(data["finance_dir"]).expanduser().resolve()
        except (json.JSONDecodeError, OSError):
            pass

    # Tier 3: default
    return default


WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
FINANCE_DIR = _resolve_finance_dir(
    default=WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macwiki" / "finance"
)
STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo_reading"
MANIFEST_PATH = STATE_DIR / "finance_compiled_manifest.json"
# 保留别名供老调用方/调试使用（指向同一解析结果，零行为差异）
COMPILED_DIR = FINANCE_DIR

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
        from datetime import date as date_type
        parsed = yaml.safe_load(yaml_block)
        if isinstance(parsed, dict):
            # Convert non-serializable types
            result = {}
            for k, v in parsed.items():
                if isinstance(v, date_type):
                    result[k] = v.isoformat()
                else:
                    result[k] = v
            return result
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


def build_manifest() -> List[Dict[str, Any]]:
    """Scan finance directory and build manifest entries.

    扫描 FINANCE_DIR（默认 skills/rainevo/memory/macwiki/finance）下所有 .md 文件；
    跳过 index/log/hot/README 类元文件；类别取相对路径首段（如 个股分析/000001.SZ-...）。
    """
    entries: List[Dict[str, Any]] = []

    if not FINANCE_DIR.exists():
        print(f"WARNING: finance dir not found: {FINANCE_DIR}", file=sys.stderr)
        return entries

    for md_path in sorted(FINANCE_DIR.rglob("*.md")):
        # Skip index.md, log.md, hot.md, README files
        if md_path.name in ("index.md", "log.md", "hot.md", "README.md"):
            continue
        # Skip files in directories that are purely meta
        rel = md_path.relative_to(FINANCE_DIR)
        parts = rel.parts

        # Determine category from parent dir name
        category = parts[0] if len(parts) >= 2 else "未分类"

        # Extract stock info
        stock_code, stock_name = extract_stock_info(category, md_path.name)

        # Read file and parse frontmatter
        text = md_path.read_text(encoding="utf-8", errors="replace")
        fm = _parse_frontmatter(text)
        mtime, size = _get_mtime_size(md_path)

        # Extract fields from frontmatter
        title = fm.get("title", md_path.stem)
        domain = fm.get("domain", "finance")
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
            "domain": domain,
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


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Generate finance compiled manifest")
    parser.add_argument("--json", action="store_true", help="Output manifest to stdout")
    args = parser.parse_args()

    entries = build_manifest()

    # Always write to state file
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    manifest_data = {
        "generated_at": datetime.now().isoformat(),
        "count": len(entries),
        "entries": entries,
    }
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        json.dumps(manifest_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Manifest written: {MANIFEST_PATH} ({len(entries)} entries)", file=sys.stderr)

    if args.json:
        print(json.dumps(manifest_data, ensure_ascii=False, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
