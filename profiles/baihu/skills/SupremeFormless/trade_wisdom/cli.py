"""CLI entrypoint for trade_wisdom imports."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

import psycopg

from .extractor import DEFAULT_DB_DSN, compute_trade_wisdom
from .matcher import extract_closed_trades
from .statement_parser import parse_excel
from .writer import write_wisdom


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "parse":
        return run_parse(args)
    parser.print_help()
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import and analyze external trade statements")
    subparsers = parser.add_subparsers(dest="command")

    parse_parser = subparsers.add_parser("parse", help="Parse an Excel trade statement")
    parse_parser.add_argument("--file", required=True, help="Excel statement path")
    parse_parser.add_argument("--map-file", help="JSON source-to-canonical column mapping")
    parse_parser.add_argument("--dry-run", action="store_true", help="Analyze without writing DB")
    parse_parser.add_argument("--dsn", default=DEFAULT_DB_DSN, help="PostgreSQL connection string")
    return parser


def run_parse(args: argparse.Namespace) -> int:
    df = parse_excel(args.file, map_file=args.map_file)
    trades = extract_closed_trades(df)

    with psycopg.connect(args.dsn) as conn:
        records = compute_trade_wisdom(
            trades,
            conn=conn,
            source_file=Path(args.file).name,
            source="external",
        )
        inserted = 0
        if not args.dry_run:
            inserted = write_wisdom(conn, records)

    report = build_report(df_count=len(df), trades=trades, records=records, inserted=inserted)
    print_report(report, dry_run=args.dry_run)
    return 0


def build_report(
    df_count: int,
    trades: list[dict[str, Any]],
    records: list[dict[str, Any]],
    inserted: int,
) -> dict[str, Any]:
    category_counts = Counter(str(record.get("pnl_category")) for record in records)
    pnl_values = [float(record["pnl_pct"]) for record in records if record.get("pnl_pct") is not None]
    score_values = [
        float(record["feature_vector"].get("continuous", {}).get("trend_score", 0.0))
        for record in records
        if isinstance(record.get("feature_vector"), dict)
    ]
    return {
        "parsed_rows": df_count,
        "closed_trades": len(trades),
        "extreme_trades": len(records),
        "category_counts": dict(category_counts),
        "pnl_pct": _distribution(pnl_values),
        "trend_score": _distribution(score_values),
        "inserted": inserted,
    }


def print_report(report: dict[str, Any], dry_run: bool) -> None:
    mode = "DRY-RUN" if dry_run else "WRITE"
    print(f"Trade wisdom analysis report ({mode})")
    print("=" * 40)
    print(f"解析行数: {report['parsed_rows']}")
    print(f"已了结交易: {report['closed_trades']}")
    print(f"极值交易: {report['extreme_trades']}")
    print(f"分类分布: {json.dumps(report['category_counts'], ensure_ascii=False)}")
    print(f"PnL 分布: {json.dumps(report['pnl_pct'], ensure_ascii=False)}")
    print(f"趋势得分分布: {json.dumps(report['trend_score'], ensure_ascii=False)}")
    if dry_run:
        print("写入: dry-run，未写入数据库")
    else:
        print(f"写入: {report['inserted']} 条")


def _distribution(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "min": None, "max": None, "avg": None}
    return {
        "count": len(values),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "avg": round(sum(values) / len(values), 4),
    }


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
