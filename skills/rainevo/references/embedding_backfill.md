# gbrain Embedding Backfill / Recovery

Class: how to recover a `gbrain` index where chunks are missing embeddings
(model migration, server outage, model field mismatch). Covers wall-clock
budgets, batch sizing, progress verification, and stuck-chunk diagnosis.

## When to use

- `gbrain query` returns nothing for known-good Wiki pages (hybrid search blocked)
- `psql ... content_chunks` shows `embedding IS NULL` rows after a model or
  config change
- A previous embed run errored mid-way and left chunks with `model` set but
  no actual embedding vector
- You want to fill the index without re-running the whole pipeline

## Canonical pattern

```bash
# Background, budget-aware, resumable. Runs ~30 min by default.
unset LLAMA_API_KEY
cd ~/.hermes
gbrain embed --stale --batch-size 64 --max-concurrent 2
```

Key behaviors:

- **Default wall-clock budget = 1,800,000 ms (30 min).** The process exits
  cleanly with `[embed] wall-clock budget ... exceeded; exiting cleanly.
  Re-run picks up via partial index.` This is by design — never set the
  budget high enough to block the foreground for hours. Run multiple short
  rounds instead.
- **Resume via partial index.** Subsequent `gbrain embed --stale` invocations
  skip pages whose chunks already have a matching embedding. Re-runs are
  cheap; never try to do one giant run.
- **Background + `notify_on_complete=true`.** Use Hermes `terminal(background=true,
  notify_on_complete=true)` so you get a single notification on exit instead of
  polling.
- **Always `unset LLAMA_API_KEY`** when the embedding provider is local
  `llama-server`. If the env var is set, gbrain may route to a paid provider
  instead and silently bill for the run.

## Verification (run after every round)

```sql
-- Overall stale count
SELECT count(*) AS total,
       count(embedding) AS embedded,
       count(*) - count(embedding) AS stale
FROM content_chunks;

-- Where the stale chunks are (model field tells you the orphan-model story)
SELECT model, count(*)
FROM content_chunks
WHERE embedding IS NULL
GROUP BY model
ORDER BY count(*) DESC;

-- Pages driving the failures (titles reveal PNG-extracted or other hard cases)
SELECT c.page_id, p.title, c.chunk_index,
       length(c.chunk_text) AS txt_len, c.model
FROM content_chunks c JOIN pages p ON c.page_id = p.id
WHERE c.embedding IS NULL
ORDER BY length(c.chunk_text) DESC
LIMIT 20;
```

## Stuck-chunk diagnosis

If 99% complete but ~few-hundred chunks won't embed, check the title pattern
and chunk size first. Common pattern: PNG-extracted pages (titles like
`5.png - Part 2`, `ima-2026-05-21-X`) with chunks ~6000 chars hit llama-server
timeouts even though llama-server itself is healthy on direct curl. The
chunk content is fine; the timeout is on the per-chunk embed call path.

Diagnosis & retry pattern:

1. Identify stuck pages: `... GROUP BY page_id` from the queries above.
2. Retry once with reduced concurrency:
   `gbrain embed --stale --batch-size 8 --max-concurrent 1` (one round only).
3. If still stuck: those are PNG/OCR-extracted pages where the local
   embedding server cannot service the chunk size. Either accept the gap
   (typically < 0.5% of total) or switch only those pages to a remote
   provider — never blanket-migrate the whole index.

## Model field gotchas

- DB `content_chunks.model` may show a slightly different string than the
  gbrain config (`gte-Qwen2-1.5B-instruct-Q4_K_M.gguf` vs
  `llama-server:gte-Qwen2-1.5B-instruct-Q4_K_M-1536`). Both refer to the
  same model. Don't treat a string mismatch as a real model conflict.
- An orphaned record has `model` populated but `embedding IS NULL`. It
  comes from a previous failed run that wrote the row marker but lost the
  vector. These count as stale and are cleaned up by `--stale`.
- The original zeroentropyai / text-embedding-3-small model name may
  remain on chunks that were never re-embedded under the new model. That's
  expected — only re-mark them when an actual vector is written.

## Pitfalls

- **Don't disable the budget to "save round-trips".** A 4-hour foreground
  run is worse than four 30-minute background rounds with notifications.
- **Don't blanket switch providers when <1% is stuck.** Local stays cheap;
  remote switch costs API spend and re-embeds already-embedded chunks.
- **Don't run with high concurrency against a single local server.**
  `--max-concurrent 2` is the safe ceiling for llama-server on M-series
  Mac; higher values surface as timeouts that look like provider failures.
- **Don't forget `unset LLAMA_API_KEY`.** A stale env var silently switches
  the provider and bills the run.

## Done condition

Acceptable end state: `stale` count < 1% of `total`, and the remaining
stale chunks are concentrated in 1–5 PNG/OCR pages. Document the leftover
count in a Rainevo crystallize note if it matters; otherwise proceed.