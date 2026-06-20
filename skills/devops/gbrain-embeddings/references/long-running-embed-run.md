# Long-running Embed Run — Session Log

Real progress log from a 2026-06-19 drain of the 182K-chunk gbrain brain
using local llama-server (`gte-Qwen2-1.5B-instruct-Q4_K_M-1536`).
Reproduces the exact wall-clock budget loop pattern.

## Setup

- Engine: Postgres (`postgresql://loyu@localhost:5432/gbrain`)
- Config: `~/.gbrain/config.json` → `embedding_model: "llama-server:gte-Qwen2-1.5B-instruct-Q4_K_M-1536"`
- llama-server: `127.0.0.1:18088`
- Command: `cd ~/.hermes && unset LLAMA_API_KEY; gbrain embed --stale --batch-size 64 --max-concurrent 2`

## Round-by-round results

| Round | Pages this run | Chunks this run | Cumulative stale chunks |
|------:|---------------:|----------------:|------------------------:|
| start | — | — | 44,974 |
| 1 | 166/762 (21%) | 3,734 | ~44,974 (estimate) |
| 2 | 289/703 (41%) | 9,121 | 35,817 |
| 3 | 241/1689 (14%) | 6,378 | 29,618 |
| 4 | 411/930 (44%) | 8,429 | 21,299 |
| 5 | 391/668 (58%) | 8,457 | 12,880 |
| 6 | 347/404 (85%) | 7,606 | 5,312 |
| 7 | 200/168 (119%) | 4,956 | 394 |
| 8 | 17/14 (121%) | 38 (mostly failed) | 394 |
| 9 | 62/54 (114%) [b8/c1] | 432 | **0** ✅ |

**Total: 9 rounds × 30 min ≈ 4.5 hours to drain 182K-chunk brain.**

Note how the "X/Y pages" denominator varies wildly between rounds
(762 → 703 → 1689 → 930 → 668 → 404 → 168 → 14 → 54). This is **NOT a bug** — Y is the count of
pages with at least one stale chunk at the start of each round. As pages are
fully drained, they drop off the list, and other pages (with newly-detected
stale chunks) get added. Round 9's Y=54 includes the 5 stubborn PNG pages
plus other recently-detected stale pages.

## Start-of-run message: "[embed] invalidated N chunk(s) embedded under a prior model signature"

This appears at the start of `embed --stale` when the current config model
differs from chunks already in DB. The embed pipeline:
1. Detects the model signature mismatch
2. Invalidates (clears) those chunks' `embedding` vectors
3. Re-embeds them with the current config model on this run

If you see this, it's working correctly — those chunks will be re-embedded
this round. Don't worry unless the run later fails before completing the
re-embed (then you're back to half-finished state).

## The `model` field doesn't update on re-embed (metadata quirk)

When chunks get re-embedded with a different model, the `embedding` vector
IS updated to the new model's output, but the `model` column keeps its
**original value** (the first model that ever embedded the chunk).

Example after switching from `zeroentropyai:zembed-1` to `llama-server:gte-Qwen2-...`:

```sql
SELECT model, count(*) FROM content_chunks WHERE embedding IS NOT NULL GROUP BY model;
```

Returns: `zeroentropyai:zembed-1 | 182331` — even though all 182K embeddings
were just regenerated with llama-server.

**Implication:** The `model` column is a *historical* record of the first
embedding, not the current one. Don't use it to verify which model produced
the active embeddings. Use `embedded_at` timestamps + a sample-test query
instead. This does NOT affect search quality — the vectors are from the
new model, just the metadata label is stale.

## Stubborn PNG pages (last 0.1%)

After round 8, only 218 chunks across 5 pages remained (`宏观研究/ima-2026-05-21-*`,
all PNG-extracted). Default `--batch-size 64 --max-concurrent 2` repeatedly
timed out on these pages. Switching to `--batch-size 8 --max-concurrent 1`
finished them all in one round (62 pages, 432 chunks). The smaller batch
prevents llama-server from queueing too many concurrent requests for the
same page.

## Hybrid search verification command

After 100% completion, verify hybrid search works:

```bash
gbrain query "宏观研究 通胀" --limit 3
```

(Not `gbrain search --hybrid` — that flag doesn't exist. `gbrain search` is
keyword/tsvector only. `gbrain query` is the actual hybrid vector+keyword
search with RRF + multi-query expansion.)

Expected: scores 0.85+ for relevant chunks, semantic matches even when
keyword match is weak.

## Diagnostic SQL

```sql
-- Real KPI: stale chunks
SELECT count(*) AS total,
       count(embedding) AS embedded,
       count(*) - count(embedding) AS stale
FROM content_chunks;

-- Half-finished embeddings: model set but no vector
SELECT model, count(*)
FROM content_chunks
WHERE embedding IS NULL
GROUP BY model
ORDER BY count(*) DESC;

-- Model distribution (all chunks)
SELECT model, count(*)
FROM content_chunks
WHERE embedding IS NOT NULL
GROUP BY model
ORDER BY count(*) DESC;
```

Typical output for this brain (post-migration):

```
total_chunks | embedded | stale
-------------+----------+-------
   182,331   | 169,451  | 12,880

         model          | count
------------------------+--------
 zeroentropyai:zembed-1  | 152,713
 gte-Qwen2-1.5B-...gguf |  24,687  ← half-finished from prior failed runs
 zeroentropyai:zembed-1 |   4,931   ← original chunks never embedded
```

## Pitfalls observed

1. **Per-page timeouts** — Some pages consistently timeout even at default
   settings (notably PNG-extracted ones like
   `skills/rainevo/memory/macclaw/finance/compiled/个股分析/readme` or
   `finance/raw/宏观研究/ima-2026-05-21-*`). llama-server times out
   individual page requests. First-level timeout is non-fatal (the run
   continues); but if 100% completion is needed, final cleanup requires
   `--batch-size 8 --max-concurrent 1` to drain the stubborn tail.
2. **Counters move down between rounds** — Round 3 started at "241/1689 (14%)"
   but round 4 started at "411/930 (44%)". The denominator shrunk from 1689
   to 930 because many pages got fully drained in round 3.
3. **Speed scales up after partial drain** — Round 1 took 30 min for 166 pages;
   round 4 took 30 min for 411 pages. Larger remaining pages tend to have
   bigger chunks (more stale per page) so progress in chunks is steadier.
4. **Cron `gbrain maintain` may not drain stubborn pages** — Cron uses default
   settings (likely batch 64/concurrency 2). If manual run stalls at <500
   chunks on stubborn PNG pages, the cron won't necessarily finish them
   either. Run manual cleanup with gentler settings to truly reach 0.

## When to stop

Stop when `count(*) - count(embedding) = 0`. Anything <1000 is fine to leave
for the next `gbrain maintain` cron cycle (which auto-embeds stale chunks on
its 2-hour interval) — **unless** the remaining chunks are concentrated in
stubborn PNG pages (see Pitfall #1). In that case, cron won't drain them
either; do a final manual cleanup run with `--batch-size 8 --max-concurrent 1`.