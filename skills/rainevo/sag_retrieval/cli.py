#!/usr/bin/env python3
"""SAG 多跳检索 CLI 入口 — 可被 cron/agent shell 调用。"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from typing import Sequence

from . import build_sag_arm, SagOpts


def parse_args(
    argv: Sequence[str] | None = None,
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="SAG multi-hop retrieval (Rainevo sub-module)",
    )
    parser.add_argument(
        "query", type=str, help="Search query"
    )
    parser.add_argument(
        "--depth",
        type=int,
        default=2,
        help="Max hop depth (default: 2)",
    )
    parser.add_argument(
        "--max-entities",
        type=int,
        default=5,
        help="Max entities per stage",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output JSON",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Per-call timeout (seconds)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Debug logging",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.INFO)

    opts = SagOpts(
        max_depth=args.depth,
        max_entities=args.max_entities,
        timeout_per_call=args.timeout,
        verbose=args.verbose,
    )

    # 同步调用（内部异步转为同步）
    result = asyncio.run(build_sag_arm(args.query, opts=opts))

    if args.json:
        print(
            json.dumps(
                result.to_dict(),
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"ok: {result.ok}")
        print(f"hops: {result.hops}")
        print(
            f"entities: {len(result.entities)} — "
            f"{', '.join(e.name for e in result.entities)}"
        )
        print(f"facts: {len(result.facts)}")
        print(f"pages: {len(result.pages)}")
        print(f"duration: {result.meta.duration_ms}ms")
        if result.meta.error:
            print(
                f"error: {result.meta.error}", file=sys.stderr
            )

    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
