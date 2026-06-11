"""daily_21.py — CLI entry point for the 21:00 fused daily report.

Usage::

    python -m analysis.fused_report.daily_21 --date 2026-05-27 --output /path/to/report.md
    python -m analysis.fused_report.daily_21 --date 2026-05-27 --send
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

from skills.SupremeFormless.analysis.fused_report.fetcher import fetch_daily_fused_data
from skills.SupremeFormless.analysis.fused_report.renderer import render_daily_report

logger = logging.getLogger(__name__)

# Project root for default output path resolution
_PROJECT_ROOT = Path(__file__).resolve().parents[2]  # skills/SupremeFormless/

# Where reports are saved
_OUTPUT_DIR = _PROJECT_ROOT / "reports" / "supremeformless" / "fused_report"

# Hermes CLI and Feishu target
HERMES_MESSAGE_CLI = os.environ.get("HERMES_MESSAGE_CLI", "/opt/homebrew/bin/hermes")
FEISHU_TARGET = "user:ou_8968f16286b54723a71566fe6fc701a5"


def generate_daily_21_report(
    trade_date: str | date | None = None,
    output_path: str | None = None,
    send_to_feishu: bool = False,
) -> str:
    """Generate the 21:00 fused daily report.

    Parameters
    ----------
    trade_date:
        Target trading day as ``str`` (YYYY-MM-DD) or ``date``.  Defaults to today.
    output_path:
        Where to write the report.  Defaults to
        ``reports/supremeformless/fused_report/YYYY-MM-DD.md``.
    send_to_feishu:
        If ``True``, push the report via ``hermes message send``.

    Returns
    -------
    str
        The rendered Markdown report.
    """
    # resolve trade_date
    if trade_date is None:
        dt = date.today()
    elif isinstance(trade_date, str):
        dt = date.fromisoformat(trade_date)
    elif isinstance(trade_date, date):
        dt = trade_date
    else:
        raise TypeError(f"trade_date must be str, date, or None; got {type(trade_date)}")

    # fetch data
    logger.info("fetching fused data for %s ...", dt.isoformat())
    data = fetch_daily_fused_data(trade_date=dt)

    # render
    logger.info("rendering report ...")
    report_md = render_daily_report(data)

    # resolve output path
    if output_path is None:
        _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        output_path = str(_OUTPUT_DIR / f"{dt.isoformat()}.md")

    # write to file
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(report_md)
    logger.info("report written to %s (%d chars)", output_path, len(report_md))

    # optionally send to Feishu
    if send_to_feishu:
        sent = _send_to_feishu(report_md, dt)
        if sent:
            logger.info("report pushed to Feishu")
        else:
            logger.warning("failed to push report to Feishu")

    return report_md


def _send_to_feishu(report_md: str, trade_date: date) -> bool:
    """Push the report markdown to Feishu via ``hermes message send``.

    The full report markdown is sent as one message.  If it exceeds a safe
    character budget (3000), it is truncated with a note pointing to the
    local file.
    """
    MAX_CHARS = 3000
    if len(report_md) > MAX_CHARS:
        file_path = str(_OUTPUT_DIR / f"{trade_date.isoformat()}.md")
        body = (
            report_md[:MAX_CHARS - 200]
            + "\n\n---\n\n> ⚠️ 报告内容已截断。完整文件见："
            + file_path
        )
    else:
        body = report_md

    # Inline message: compact header for WeChat/Feishu card display
    header = f"📊 SupremeFormless 21点融合报告 — {trade_date.isoformat()}\n\n"
    message = header + body

    try:
        proc = subprocess.run(
            [
                HERMES_MESSAGE_CLI, "message", "send",
                "--channel", "feishu",
                "--target", FEISHU_TARGET,
                "--message", message,
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            logger.error("hermes send stderr: %s", proc.stderr.strip())
        return proc.returncode == 0
    except subprocess.TimeoutExpired:
        logger.error("hermes send timed out after 120s")
        return False
    except FileNotFoundError:
        logger.error("hermes CLI not found at %s", HERMES_MESSAGE_CLI)
        return False
    except Exception as exc:
        logger.exception("hermes send failed: %s", exc)
        return False


# ------------------------------------------------------------------ CLI entry


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate SupremeFormless 21:00 fused daily report",
    )
    parser.add_argument(
        "--date",
        help="Trade date in YYYY-MM-DD format (default: today)",
    )
    parser.add_argument(
        "--output",
        help="Output file path (default: reports/supremeformless/fused_report/<date>.md)",
    )
    parser.add_argument(
        "--send",
        action="store_true",
        help="Push the report to Feishu after generation",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)

    try:
        generate_daily_21_report(
            trade_date=args.date,
            output_path=args.output,
            send_to_feishu=args.send,
        )
        return 0
    except Exception:
        logger.exception("daily_21 failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
