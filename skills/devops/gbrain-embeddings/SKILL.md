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

- **Embedding runs through Ollama** (port 11434), model `bge-m3` (1024d)
- **27B chat/completion model:** standalone llama-server (port 18085) — separate from embedding
- **12B model deprecated and removed** (`hermes-gemma4-12b-sidecar` + `smallcode-llama` provider)
- **User preference:** local embedding preferred over cloud API
- **Config keys:** `embedding_model`, `embedding_dimensions`, `provider_base_urls`

## 1. Local Embedding Setup (via Ollama)

### Architecture

- Ollama (port 11434) manages the embedding model `bge-m3` (1024d)
- gbrain config: `embedding_model: "ollama:bge-m3"`, `embedding_dimensions: 1024`
- `provider_base_urls: {"ollama": "http://127.0.0.1:11434/v1", "llama-server": "http://127.0.0.1:11434/v1"}`（两个 key 指向同一 Ollama）
- Hermes `llama` provider config: `key_env: HERMES_OLLAMA_KEY`（NOT `LLAMA_API_KEY`）

### 配置修改后必须重启 rainevo server（stale config 坑）

`~/.gbrain/config.json` 改了 `embedding_model` / `embedding_dimensions` / `provider_base_urls` 后，**正在运行的** rainevo/gbrain server（`bun src/cli.ts serve`，端口 3133）**不会自动重载**——它启动时把这些字段缓存在内存里。后续 `put_page` 会继续报旧模型名（如 `model "gte-Qwen2-1.5B-instruct-Q4_K_M-1536" not found`），即使 config 文件和 Ollama 都已切到新模型。

**诊断**：
```bash
# Config 看起来对
cat ~/.gbrain/config.json | python3 -m json.tool | grep embedding_model
# 但 put_page 还是报旧模型 → 服务进程是旧配置（2026-06-22 实测）
```

**修复流程**（每次切 embedding 后必走）：
```bash
# 1. 找 rainevo server PID
lsof -i :3133
# 2. 杀掉（Hermes gateway 不自动重启 MCP server，需要手动 spawn）
kill <PID>
# 3. 重启（用 terminal background=true 跟踪生命周期）
cd ~/.hermes/skills/rainevo/gbrain && bun src/cli.ts serve
# 4. 验证端口监听
sleep 3 && lsof -i :3133
# 5. 写一个 probe 页面验证 embedding 走通（test slug，写完即删）
```

**预防**：切 embedding 配置后第一件事就是 kill + restart server；改 config 但忘重启是最常见的"明明配置对为什么还报旧错"原因。

### Pitfalls

**`LLAMA_API_KEY` env var poisons Ollama subprocess:**
- **Symptom:** Embedding requests through Ollama return `401 Invalid API Key`, wrapped as `"tokenize error: {...401}"`
- **Root cause:** `LLAMA_API_KEY` env var (from `.env`) is inherited by Ollama's child `llama-server` process. Ollama v0.30.9+ detects this env var and automatically enables API key authentication on all endpoints. Ollama's proxy does NOT forward `Authorization` headers to the child process, so every embedding request fails 401.
- **Fix:** Rename the env var in `~/.hermes/.env` (and all profile `.env` files) from `LLAMA_API_KEY=hermes-local` to `HERMES_OLLAMA_KEY=hermes-local`. Update `~/.hermes/config.yaml` `key_env: LLAMA_API_KEY` → `key_env: HERMES_OLLAMA_KEY`. After the rename, `LLAMA_API_KEY` is no longer set in the environment, Ollama's child processes don't require auth, and embedding works through Ollama without any auth header.
- **Detection:** `curl http://127.0.0.1:11434/v1/embeddings -H "Content-Type: application/json" -d '{"model":"gte-qwen2-1.5b","input":"hello"}'` returns 401 when poisoned, 1536-dim vector when fixed.

**gbrain gateway.ts preflight blocks:**
- **Symptom:** `gbrain embed --all` returns `user_provided_model_unset`
- **Root cause:** `src/core/ai/gateway.ts` `diagnoseEmbedding()` rejects when `user_provided_models: true + models: []`
- **Fix:** Add `modelStr === DEFAULT_EMBEDDING_MODEL` guard before rejecting

### API Key Mismatch

Legacy: `LLAMA_API_KEY` env var was inherited by Ollama's child llama-server, causing 401 on all embedding endpoints. **Current state:** renamed to `HERMES_OLLAMA_KEY` in all `.env` files, `key_env` in `config.yaml` updated accordingly. Embedding goes through Ollama without auth. See `references/embedding-ollama-auth-repair.md` for the complete root cause analysis and fix log.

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
gbrain embed --stale --batch-size 64 --max-concurrent 2
```

Run this via `terminal(background=true, notify_on_complete=true, timeout=7200)` so Hermes auto-notifies on exit. Then check actual progress with SQL:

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

### Diagnose: Check Current Config First

When crystallize/embedding fails with "model not found", check `~/.gbrain/config.json` IMMEDIATELY — the current config may differ from your cached assumption. On 2026-06-21, config had `ollama:bge-m3` (1024d) but I reported the old `gte-Qwen2-1.5B` error without verifying first.

## References

- `references/embedding-provider-migration.md` — Full migration reference with provider-specific recipes and troubleshooting table
- `references/long-running-embed-run.md` — Real session log from a 9-round (~4.5 hour) drain of a 182K-chunk brain to 0 stale
- `references/embedding-ollama-auth-repair.md` — Root cause analysis of `LLAMA_API_KEY` env var poisoning Ollama subprocess, the fix (rename to `HERMES_OLLAMA_KEY`), and verification steps