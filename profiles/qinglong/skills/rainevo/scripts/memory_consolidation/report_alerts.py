#!/usr/bin/env python3
"""Report alerts from state/rainevo/alerts.jsonl.

Usage:
    report_alerts.py [--json]

Outputs a summary of unprocessed alerts, designed to be consumed by
盘前/盘后简报 or other monitoring dashboards.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path("/Users/loyuruan/.hermes/workspace")
ALERTS_FILE = WORKSPACE_ROOT / "state" / "rainevo" / "alerts.jsonl"


def load_unprocessed_alerts() -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    if not ALERTS_FILE.exists():
        return alerts

    try:
        with ALERTS_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    alert = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not alert.get("resolved") and not alert.get("acknowledged"):
                    alerts.append(alert)
    except Exception:
        pass
    return alerts


def summarize_alerts(alerts: list[dict[str, Any]]) -> dict[str, Any]:
    severity_counts: dict[str, int] = {}
    for alert in alerts:
        sev = alert.get("severity", "unknown")
        severity_counts[sev] = severity_counts.get(sev, 0) + 1

    latest = None
    if alerts:
        latest = max(alerts, key=lambda a: a.get("timestamp", ""))

    return {
        "total_unprocessed": len(alerts),
        "severity_breakdown": severity_counts,
        "latest_alert_timestamp": latest.get("timestamp") if latest else None,
        "latest_alert_message": (latest.get("message", "")[:200] if latest else None),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Report rainevo alerts summary")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    alerts = load_unprocessed_alerts()
    summary = summarize_alerts(alerts)

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "alerts_file_exists": ALERTS_FILE.exists(),
        "alerts_file_path": str(ALERTS_FILE.relative_to(WORKSPACE_ROOT)),
        "summary": summary,
        "has_unprocessed": summary["total_unprocessed"] > 0,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Alerts Report — {report['timestamp']}")
        print(f"Alerts file: {report['alerts_file_path']} ({'exists' if report['alerts_file_exists'] else 'missing'})")
        print(f"Unprocessed alerts: {summary['total_unprocessed']}")
        if summary["severity_breakdown"]:
            print("Severity breakdown:")
            for sev, count in summary["severity_breakdown"].items():
                print(f"  {sev}: {count}")
        if summary["latest_alert_timestamp"]:
            print(f"Latest alert: [{summary['latest_alert_timestamp']}] {summary['latest_alert_message']}")
        print("-" * 40)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
