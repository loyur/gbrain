#!/usr/bin/env python3
"""Fast re-embed for gbrain content_chunks.

This intentionally updates content_chunks by chunk id instead of going through
gbrain's page-level upsert path. It is for dimension/model rebuilds.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from typing import Any
from urllib import error, request

import psycopg


DEFAULT_DATABASE_URL = "postgresql://loyu@localhost:5432/gbrain"
DEFAULT_BASE_URL = "http://127.0.0.1:18088/v1"
DEFAULT_MODEL = "hermes-embedding-gte-qwen2-1.5b-1536"
DEFAULT_DIMENSIONS = 1536

STOP = False


def _handle_stop(signum: int, _frame: Any) -> None:
    global STOP
    STOP = True
    print(f"[signal] received {signum}, stopping after current batch", flush=True)


def _embed_batch(
    base_url: str,
    model: str,
    texts: list[str],
    timeout: int,
    retries: int,
    dimensions: int,
) -> list[list[float]]:
    payload = json.dumps({"model": model, "input": texts}).encode("utf-8")
    req = request.Request(
        f"{base_url.rstrip('/')}/embeddings",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with request.urlopen(req, timeout=timeout) as resp:
                obj = json.loads(resp.read())
            break
        except (TimeoutError, error.HTTPError, error.URLError) as exc:
            last_err = exc
            if attempt >= retries:
                raise
            time.sleep(min(2 ** attempt, 10))
    else:
        raise RuntimeError(f"embedding request failed: {last_err}")
    data = obj.get("data") or []
    if len(data) != len(texts):
        raise RuntimeError(f"embedding count mismatch: got {len(data)}, expected {len(texts)}")
    vectors = [item["embedding"] for item in sorted(data, key=lambda item: item["index"])]
    bad = [len(v) for v in vectors if len(v) != dimensions]
    if bad:
        raise RuntimeError(f"embedding dimension mismatch: {bad[:5]}")
    return vectors


def _vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.8g}" for x in vec) + "]"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", default=os.environ.get("GBRAIN_DATABASE_URL", DEFAULT_DATABASE_URL))
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--dimensions", type=int, default=DEFAULT_DIMENSIONS)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument(
        "--order",
        choices=["token_count", "id"],
        default="token_count",
        help="token_count restores many short chunks first; id preserves physical order",
    )
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--max-batches", type=int, default=0, help="0 means run until complete")
    parser.add_argument("--log-every", type=int, default=10)
    parser.add_argument("--idle-on-complete", type=int, default=0, help="sleep this many seconds after completion")
    args = parser.parse_args()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    total_done = 0
    started = time.monotonic()
    batches = 0

    with psycopg.connect(args.database_url, autocommit=True) as conn:
        conn.execute("SET statement_timeout = '10min'")
        while not STOP:
            done = False
            order_sql = "token_count NULLS LAST, id" if args.order == "token_count" else "id"
            with conn.transaction():
                rows = conn.execute(
                    f"""
                    SELECT id, chunk_text
                      FROM content_chunks
                     WHERE embedding IS NULL
                     ORDER BY {order_sql}
                     LIMIT %s
                       FOR UPDATE SKIP LOCKED
                    """,
                    (args.batch_size,),
                ).fetchall()
                if not rows:
                    print("[done] no stale chunks remain", flush=True)
                    done = True
                else:
                    ids = [int(row[0]) for row in rows]
                    texts = [str(row[1]) for row in rows]
                    token_counts = [len(text) // 4 for text in texts]
                    t0 = time.monotonic()
                    vectors = _embed_batch(args.base_url, args.model, texts, args.timeout, args.retries, args.dimensions)
                    embed_s = time.monotonic() - t0

                    params = [(_vector_literal(vec), args.model, chunk_id) for chunk_id, vec in zip(ids, vectors)]
                    with conn.cursor() as cur:
                        cur.executemany(
                            """
                            UPDATE content_chunks
                               SET embedding = %s::vector,
                                   model = %s,
                                   embedded_at = now()
                             WHERE id = %s
                               AND embedding IS NULL
                            """,
                            params,
                        )

            if done:
                if args.idle_on_complete > 0:
                    time.sleep(args.idle_on_complete)
                break

            total_done += len(rows)
            batches += 1
            if batches % args.log_every == 0 or batches == 1:
                elapsed = time.monotonic() - started
                missing = conn.execute(
                    "SELECT count(*) FROM content_chunks WHERE embedding IS NULL"
                ).fetchone()[0]
                rate = total_done / elapsed if elapsed > 0 else 0.0
                eta_h = (float(missing) / rate / 3600.0) if rate > 0 else None
                print(
                    json.dumps(
                        {
                            "batches": batches,
                            "done": total_done,
                            "last_batch": len(rows),
                            "approx_tokens_min": min(token_counts),
                            "approx_tokens_max": max(token_counts),
                            "approx_tokens_avg": round(sum(token_counts) / len(token_counts), 1),
                            "embed_s": round(embed_s, 3),
                            "rate_chunks_s": round(rate, 2),
                            "missing": int(missing),
                            "eta_hours": round(eta_h, 2) if eta_h is not None else None,
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )

            if args.max_batches and batches >= args.max_batches:
                print("[stop] max-batches reached", flush=True)
                break

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
