#!/usr/bin/env python3
"""
Generate a finance investment review raw wiki template.

Usage:
  python3 skills/rainevo/scripts/generate_review.py 000001.SZ --name 平安银行 --buy-date 2026-01-15 --sell-date 2026-05-10
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any


def find_workspace_root(start: Path) -> Path:
    """Find the OpenClaw workspace root from script or symlink paths."""
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "AGENTS.md").exists():
            return parent
    raise RuntimeError(f"Cannot locate workspace root from {start}")


WORKSPACE_ROOT = find_workspace_root(Path(__file__).resolve())
sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.wiki_manager.core import dump_markdown  # noqa: E402


REVIEW_DIR = (
    WORKSPACE_ROOT
    / "skills"
    / "rainevo"
    / "memory"
    / "wiki"
    / "finance"
    / "raw"
    / "投资复盘"
)


def _validate_iso_date(value: str, field_name: str) -> str:
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be YYYY-MM-DD: {value}") from exc
    return value


def _safe_filename_part(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "-", value.strip())
    cleaned = re.sub(r"-+", "-", cleaned).strip("-._")
    return cleaned or "UNKNOWN"


def build_review_markdown(
    ts_code: str,
    *,
    name: str,
    buy_date: str,
    sell_date: str,
    created: str | None = None,
) -> str:
    created_date = created or date.today().isoformat()
    title = f"{ts_code}-{name} 复盘"
    frontmatter: dict[str, Any] = {
        "title": title,
        "type": "analysis",
        "domain": "finance",
        "category": "投资复盘",
        "tags": ["复盘", "清仓", ts_code],
        "buy_date": buy_date,
        "sell_date": sell_date,
        "created": created_date,
    }
    body = f"""# {title}

- 买入日期：{buy_date}
- 卖出日期：{sell_date}

## 为什么买
- [理由1]
- [理由2]

## 为什么卖
- [理由1]
- [理由2]

## 学到了什么
- [经验教训1]
- [经验教训2]

## 假设回顾
- 买入时的关键假设：[填写]
- 假设是否成立：[是/部分/否] — [说明]
- 卖出时的关键触发：[填写]
"""
    return dump_markdown(frontmatter, body)


def generate_review(
    ts_code: str,
    *,
    name: str,
    buy_date: str,
    sell_date: str,
    output_dir: Path = REVIEW_DIR,
) -> Path:
    ts_code = ts_code.strip()
    name = name.strip() or ts_code
    if not ts_code:
        raise ValueError("ts_code is required")
    _validate_iso_date(buy_date, "buy-date")
    _validate_iso_date(sell_date, "sell-date")

    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{_safe_filename_part(ts_code)}-{_safe_filename_part(name)}-复盘.md"
    output_path = output_dir / filename
    if output_path.exists():
        raise FileExistsError(f"review already exists: {output_path}")

    output_path.write_text(
        build_review_markdown(ts_code, name=name, buy_date=buy_date, sell_date=sell_date),
        encoding="utf-8",
    )
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="生成投资复盘 raw wiki 模板")
    parser.add_argument("ts_code", help="股票代码，例如 000001.SZ")
    parser.add_argument("--name", required=True, help="股票名称")
    parser.add_argument("--buy-date", required=True, help="买入日期 YYYY-MM-DD")
    parser.add_argument("--sell-date", required=True, help="卖出日期 YYYY-MM-DD")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REVIEW_DIR,
        help="输出目录，默认 finance/raw/投资复盘",
    )
    args = parser.parse_args()

    try:
        output_path = generate_review(
            args.ts_code,
            name=args.name,
            buy_date=args.buy_date,
            sell_date=args.sell_date,
            output_dir=args.output_dir,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    print(f"[WRITE] {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
