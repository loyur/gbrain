---
name: gbrain-embeddings
description: Configure, migrate, and troubleshoot gbrain embedding providers — local llama-server, Zhipu, OpenAI, and provider-switch workflows.
version: 1.0.0
author: Hermes Agent
platforms: [linux, macos]
metadata:
  hermes:
    tags: [gbrain, embeddings, llama-server, llm, local-model, migration]
    related_skills: [llama-cpp, credential-management, hermes-memory-provider-authoring]
brain_first: false
---

# gbrain Embeddings

Configure, switch, and troubleshoot gbrain embedding providers. Covers local llama-server setup and provider migration (config → SQL → embed → verify).

## Architecture

- **Primary local model:** llama-server (port 18088), `gte-Qwen2-1.5B-instruct-Q4_K_M-1536` (1536d)
- **User preference:** local embedding preferred over cloud API, even if it requires source-code patches (e.g., gateway.ts preflight)
- **Config keys:** `embedding_model`, `embedding_dimensions`, `provider_base_urls`

## 1. Local llama-server Embedding Setup

### Architecture

- llama-server on port 18088, model `gte-Qwen2-1.5B-instruct-Q4_K_M-1536` (1536d)
- gbrain config: `embedding_model: "llama-server:<model-id>"`, `embedding_dimensions: 1536`
- `provider_base_urls: {"llama-server": "http://127.0.0.1:18088/v1"}`

### Pitfalls

**`LLAMA_API_KEY` env var overrides `--api-key`:**
- **Symptom:** All API endpoints return `401 Invalid API Key`, but `/v1/models` works
- **Root cause:** shell env `LLAMA_API_KEY` overrides `--api-key` parameter
- **Fix:** `unset LLAMA_API_KEY` before starting the server

**gbrain gateway.ts preflight blocks:**
- **Symptom:** `gbrain embed --all` returns `user_provided_model_unset`
- **Root cause:** `src/core/ai/gateway.ts` `diagnoseEmbedding()` rejects when `user_provided_models: true + models: []`
- **Fix:** Add `modelStr === DEFAULT_EMBEDDING_MODEL` guard before rejecting

### API Key Mismatch

gbrain's recipe checks `LLAMA_SERVER_API_KEY` but llama-server reads `LLAMA_API_KEY` from env. Always `unset LLAMA_API_KEY` before starting the server to avoid auth errors.

## 2. Long-running Embed Runs (Wall-clock Budget Loop)

`gbrain embed --stale` has a **hard 1,800,000 ms (30 min) wall-clock budget**
hard-coded in the embed pipeline. After hitting it, the process exits cleanly
with:

```
[embed] wall-clock budget (1800000ms) exceeded; exiting cleanly. Re-run picks up via partial index.
Embedded NNNN chunks across NNN pages
```

Large brains (e.g. 182K chunks) require **multiple sequential runs** to drain.
The partial index makes resume trivial — just rerun the same command.

### Recommended pattern: background loop

```bash
unset LLAMA_API_KEY
gbrain embed --stale --batch-size 64 --max-concurrent 2
```

Run this via `terminal(background=true, notify_on_complete=true)` so Hermes
auto-notifies on exit. Then check actual progress with SQL:

```sql
SELECT count(*) AS total,
       count(embedding) AS embedded,
       count(*) - count(embedding) AS stale
FROM content_chunks;
```

The progress line `embed.pages X/Y` is misleading: **Y is the count of pages
with at least one stale chunk**, not total chunks. Use the SQL above as the
authoritative KPI.

### Pitfalls

**Misreading "stale pages" as "stale chunks":**
- The `embed.pages X/Y` counter shows pages with at least one stale chunk.
- A page may have many chunks; one page with 1 stale chunk counts the same as
  one with 50 stale chunks in the counter.
- Real progress: query `count(*) - count(embedding)` from `content_chunks`.

**Half-finished embeddings in DB after failed runs:**
- Symptom: A previous failed embed run set `model='<model>.gguf'` on chunks
  without writing the `embedding` vector.
- These chunks have a model label but `embedding IS NULL`.
- `embed --stale` correctly picks them up, but they inflate the apparent work.
- Diagnose: `SELECT model, count(*) FROM content_chunks WHERE embedding IS
  NULL GROUP BY model;`
- Fix: Just let `--stale` finish — no manual cleanup needed.

**Stubborn PNG-extracted pages (last 0.1%) won't drain at default settings:**
- Symptom: A handful of pages (typically PNG/image-extracted, e.g.
  `finance/raw/宏观研究/ima-2026-05-21-*`) consistently time out with
  `Error embedding ...: [embed(llama-server:...)] The operation timed out`
  even though llama-server responds fine to direct curl requests.
- Chunks are normal size (~6000 chars), but the page has many of them and
  llama-server queues choke the page-level request.
- Fix: Final cleanup run with gentler settings — `--batch-size 8 --max-concurrent 1`
  finishes the last ~200 chunks in a single round. Default 64/2 cannot drain
  these stubborn pages at all.
- Verify with: `SELECT count(*) - count(embedding) FROM content_chunks;` (must = 0)

**Background run hangs without notification:**
- Symptom: You started `gbrain embed --stale` in the foreground and timed out
  after 60s, losing all progress.
- Fix: Use `terminal(background=true, notify_on_complete=true, timeout=7200)`
  so Hermes tracks the process and notifies on exit.

**Observed throughput (Mac M-series, llama-server gte-Qwen2-1.5B, batch 64, concurrency 2):**
- ~6,000–9,000 chunks per 30-min run
- ~123 pages per 30-min run
- Drain time for 182K-chunk brain to **0 stale**: 9 rounds (~4.5 hours),
  with the last round needing `--batch-size 8 --max-concurrent 1` for stubborn
  PNG pages. Default 64/2 will get you to <500 stale, but not to 0.

## 3. Provider Migration

### Quick Recipe

```bash
# 1. Edit ~/.gbrain/config.json: embedding_model, embedding_dimensions, provider_base_urls
# 2. If dimensions changed: run SQL migration (see reference)
# 3. Ensure provider API key is set in env
# 4. Run embed
gbrain embed --stale --batch-size 128 --max-concurrent 4
# 5. Verify
gbrain doctor --fast
```

### Steps

1. **Update config:** Edit `~/.gbrain/config.json` directly — `gbrain config set embedding_model` is a no-op for Postgres
2. **SQL migration:** If embedding dimensions changed, run the SQL migration (see `references/embedding-provider-migration.md`)
3. **Embed:** `gbrain embed --stale --batch-size 128 --max-concurrent 4`
4. **Verify:** `gbrain doctor --fast`

### Pitfalls

- **Batch size too small:** llama-server chunks > `-b` token limit fail silently. Set `-b` and `-ub` to at least `--ctx-size` value.
- **Zhipu balance:** Test first with `gbrain providers test --model zhipu:embedding-3 --type embedding` to verify sufficient credits.
- **API key env var mismatch:** `LLAMA_API_KEY` vs `LLAMA_SERVER_API_KEY` — the recipe checks the latter but the server reads the former.

## References

- `references/embedding-provider-migration.md` — Full migration reference with provider-specific recipes and troubleshooting table
- `references/long-running-embed-run.md` — Real session log from a 9-round (~4.5 hour) drain of a 182K-chunk brain to 0 stale; documents the wall-clock budget loop, per-round page counter, stubborn PNG-page cleanup at smaller batch settings, the `model`-field metadata quirk on re-embed, and the correct hybrid-search verification command (`gbrain query`, not `gbrain search --hybrid`).