#!/usr/bin/env python3
"""Generate daily sector/theme advisory report."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.sector import SectorReporter


def _normalize_date(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y%m%d")
        except ValueError:
            continue
    raise argparse.ArgumentTypeError("--date must be YYYYMMDD or YYYY-MM-DD")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成板块题材辅助日报")
    parser.add_argument("--dry-run", action="store_true", help="只输出 JSON 和飞书文本，不推送")
    parser.add_argument("--date", type=_normalize_date, help="交易日，YYYYMMDD 或 YYYY-MM-DD")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    payload, feishu_text = SectorReporter().build(trade_date=args.date)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print("\n--- feishu_text ---")
    print(feishu_text)

    if not args.dry_run:
        from skills.SupremeFormless.modules.operations.notify import send_feishu_message

        ok = send_feishu_message(feishu_text, title="SupremeFormless 板块题材辅助日报")
        if not ok:
            print("WARN: 飞书推送失败或未配置 webhook", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
