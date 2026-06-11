#!/usr/bin/env python3
"""Gate: validate raw stock_code/stock_name frontmatter for finance domain.

Reads all .md files under finance/raw, validates stock_code and stock_name,
and outputs a JSON report with pass/warn/block counts.

Usage:
    python3 scripts/finance_raw_stock_frontmatter_gate.py [--dry-run] [--json] [--fail-on-block]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Bootstrap workspace root
# ---------------------------------------------------------------------------
_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT: Path | None = None


def _workspace_root() -> Path:
    global _WORKSPACE_ROOT
    if _WORKSPACE_ROOT is None:
        import os
        env = os.environ.get("WORKSPACE_ROOT", "").strip()
        if env:
            _WORKSPACE_ROOT = Path(env).expanduser().resolve()
        else:
            _WORKSPACE_ROOT = _SCRIPT_DIR.parent
    return _WORKSPACE_ROOT


# ---------------------------------------------------------------------------
# Stock code validation
# ---------------------------------------------------------------------------
# A-share code-segment rules:
#   000xxx, 001xxx, 002xxx, 003xxx → SZ
#   200xxx → SZ (B-share)
#   300xxx, 301xxx → SZ (ChiNext)
#   600xxx, 601xxx, 603xxx, 605xxx → SH (main board)
#   688xxx, 689xxx → SH (STAR)
#   400xxx, 830xxx-870xxx, 920xxx → BJ (NEEQ / BSE)

_SZ_PREFIXES = ("000", "001", "002", "003", "200", "300", "301")
_SH_PREFIXES = ("600", "601", "603", "605", "688", "689")
_BJ_PREFIXES = ("400", "830", "831", "832", "833", "834", "835", "836", "837",
                 "838", "839", "840", "841", "842", "843", "844", "845", "846",
                 "847", "848", "849", "850", "851", "852", "853", "854", "855",
                 "856", "857", "858", "859", "860", "861", "862", "863", "864",
                 "865", "866", "867", "868", "869", "870", "920")

STOCK_CODE_RE = re.compile(
    r"^(\d{6})\.(SZ|SH|BJ)$"
)

# stock_basic cache (lazily loaded from DB)
_stock_basic_cache: dict[str, str] | None = None


def _load_stock_basic() -> dict[str, str]:
    """Load ts_code → name mapping from stock_basic table."""
    global _stock_basic_cache
    if _stock_basic_cache is not None:
        return _stock_basic_cache
    import sys
    if str(_workspace_root()) not in sys.path:
        sys.path.insert(0, str(_workspace_root()))
    try:
        import psycopg
        from skills.SupremeFormless.core.settings import get_db_url
        conn = psycopg.connect(get_db_url())
        cur = conn.cursor()
        cur.execute("SELECT ts_code, name FROM public.stock_basic")
        _stock_basic_cache = {row[0]: row[1] for row in cur.fetchall()}
        conn.close()
    except Exception:
        _stock_basic_cache = {}
    return _stock_basic_cache


def validate_stock_code(code: str) -> tuple[str, str | None]:
    """Validate a stock code like '300724.SZ'.

    Returns (severity, message).
      severity: 'pass' | 'warn' | 'block'
    """
    if not code:
        return "pass", None  # no stock_code is fine
    m = STOCK_CODE_RE.match(code)
    if not m:
        return "block", f"stock_code '{code}' does not match NNNNNN.{SZ|SH|BJ} pattern"
    digits, exchange = m.groups()

    # Check code segment vs exchange
    if digits.startswith(_SZ_PREFIXES) and exchange != "SZ":
        return "block", f"stock_code '{code}': prefix {digits[:3]} should be .SZ, got .{exchange}"
    if digits.startswith(_SH_PREFIXES) and exchange != "SH":
        return "block", f"stock_code '{code}': prefix {digits[:3]} should be .SH, got .{exchange}"
    if digits.startswith(_BJ_PREFIXES) and exchange != "BJ":
        # 920xxx could be BJ, warn about wrong suffix
        if digits.startswith("920") and exchange == "SH":
            return "block", f"stock_code '{code}': 920xxx is BSE, should be .BJ not .SH"
        return "warn", f"stock_code '{code}': prefix {digits[:3]} expected .BJ, got .{exchange}"

    # If prefix doesn't match any known segment, it's suspicious
    prefix = digits[:3]
    if not (digits.startswith(_SZ_PREFIXES) or digits.startswith(_SH_PREFIXES) or digits.startswith(_BJ_PREFIXES)):
        return "block", f"stock_code '{code}': unknown code segment {prefix}"

    # Cross-check against stock_basic
    sb = _load_stock_basic()
    if code in sb:
        return "pass", None
    # Not in stock_basic — could be newly listed or delisted
    return "warn", f"stock_code '{code}' not found in stock_basic table"


def validate_stock_name(name: str) -> tuple[str, str | None]:
    """Validate a stock_name field."""
    if not name:
        return "pass", None
    # Too long — likely a title, not a stock name
    if len(name) > 20:
        return "block", f"stock_name too long ({len(name)} chars), looks like a title: '{name[:50]}'"
    # Strong title markers that never appear in real stock names
    title_markers = ("报告", "专题", "研究", "公告", "丨", "——", "！",
                     "？", "、", "。")
    if any(m in name for m in title_markers):
        return "block", f"stock_name looks like a title, not a stock name: '{name[:50]}'"
    # Colon is a strong title indicator but only if followed by more text
    if "：" in name or ":" in name:
        return "block", f"stock_name contains colon, looks like a title: '{name[:50]}'"
    return "pass", None


def validate_stock_code_name_consistency(code: str, name: str) -> tuple[str, str | None]:
    """Check code-name consistency against stock_basic."""
    if not code or not name:
        return "pass", None
    sb = _load_stock_basic()
    if code in sb:
        canonical_name = sb[code]
        # Allow partial match (e.g. "N龙辰" vs "龙辰科技")
        if canonical_name in name or name in canonical_name:
            return "pass", None
        # Relaxed: just warn if mismatch
        return "warn", f"stock_name '{name}' does not match stock_basic name '{canonical_name}' for {code}"
    return "pass", None


# ---------------------------------------------------------------------------
# YAML / frontmatter helpers (minimal, no external deps)
# ---------------------------------------------------------------------------
def _parse_frontmatter(text: str) -> dict[str, Any]:
    if not text.startswith("---\n"):
        return {}
    rest = text[4:]
    idx = rest.find("\n---\n")
    if idx < 0:
        return {}
    fm_text = rest[:idx]
    data: dict[str, Any] = {}
    current_key: str | None = None
    for raw_line in fm_text.splitlines():
        line = raw_line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") and current_key:
            data.setdefault(current_key, [])
            if isinstance(data[current_key], list):
                data[current_key].append(line[4:].strip().strip('"').strip("'"))
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        current_key = key
        if not value:
            data[key] = []
            continue
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            data[key] = [p.strip().strip('"').strip("'") for p in inner.split(",") if p.strip()]
            continue
        data[key] = value.strip('"').strip("'")
    return data


def _load_md(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---\n"):
        return {}, text
    rest = text[4:]
    idx = rest.find("\n---\n")
    if idx < 0:
        return {}, text
    return _parse_frontmatter(text), rest[idx + 5:]


# ---------------------------------------------------------------------------
# Main gate logic
# ---------------------------------------------------------------------------
def scan_raw(raw_root: Path) -> list[dict[str, Any]]:
    """Scan all .md under raw_root, return list of findings."""
    findings: list[dict[str, Any]] = []
    for path in sorted(raw_root.rglob("*.md")):
        if not path.is_file():
            continue
        try:
            fm, body = _load_md(path)
        except Exception as exc:
            findings.append({
                "file": str(path.relative_to(raw_root)),
                "severity": "block",
                "field": "parse",
                "message": f"failed to parse: {exc}",
            })
            continue

        stock_code = str(fm.get("stock_code") or "").strip()
        stock_name = str(fm.get("stock_name") or "").strip()

        if not stock_code and not stock_name:
            continue  # no stock fields, nothing to validate

        # Validate stock_code
        sev, msg = validate_stock_code(stock_code)
        if msg:
            findings.append({
                "file": str(path.relative_to(raw_root)),
                "severity": sev,
                "field": "stock_code",
                "value": stock_code,
                "message": msg,
            })

        # Validate stock_name
        sev, msg = validate_stock_name(stock_name)
        if msg:
            findings.append({
                "file": str(path.relative_to(raw_root)),
                "severity": sev,
                "field": "stock_name",
                "value": stock_name,
                "message": msg,
            })

        # Validate consistency
        if stock_code and stock_name:
            sev, msg = validate_stock_code_name_consistency(stock_code, stock_name)
            if msg:
                findings.append({
                    "file": str(path.relative_to(raw_root)),
                    "severity": sev,
                    "field": "stock_code+name",
                    "value": f"{stock_code} / {stock_name}",
                    "message": msg,
                })

    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description="Gate: validate raw stock frontmatter")
    parser.add_argument("--dry-run", action="store_true", help="No-op mode (always scans read-only)")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    parser.add_argument("--fail-on-block", action="store_true", help="Exit 1 if any blocking findings")
    args = parser.parse_args()

    ws = _workspace_root()
    raw_root = ws / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "raw"
    if not raw_root.exists():
        print(f"ERROR: raw root not found: {raw_root}", file=sys.stderr)
        return 1

    findings = scan_raw(raw_root)
    blocks = [f for f in findings if f["severity"] == "block"]
    warns = [f for f in findings if f["severity"] == "warn"]
    total_with_stock = 0
    for path in sorted(raw_root.rglob("*.md")):
        if not path.is_file():
            continue
        try:
            fm, _ = _load_md(path)
            if fm.get("stock_code") or fm.get("stock_name"):
                total_with_stock += 1
        except Exception:
            pass

    report = {
        "total_files_with_stock_fields": total_with_stock,
        "total_findings": len(findings),
        "blocking": len(blocks),
        "warnings": len(warns),
        "findings": findings,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"=== Finance Raw Stock Frontmatter Gate ===")
        print(f"Files with stock fields: {total_with_stock}")
        print(f"Findings: {len(findings)} ({len(blocks)} blocking, {len(warns)} warnings)")
        print()
        for f in findings:
            icon = "🚫" if f["severity"] == "block" else "⚠️"
            val = f.get("value", "")
            print(f"  {icon} [{f['field']}] {f['file']}")
            print(f"     value: {val}")
            print(f"     {f['message']}")
        print()

    if args.fail_on_block and blocks:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
