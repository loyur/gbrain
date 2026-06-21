# Embedding Provider Migration — Full Reference

Switching gbrain's embedding provider on an existing Postgres brain requires a
multi-step dance: config change → SQL column alter → re-embed.

## Overview

gbrain stores the embedding config in **`~/.gbrain/config.json`** (file plane).
The `embedding_model` field uses `provider:model` format. `provider_base_urls`
maps provider names to API base URLs.

Available embedding providers (from `src/core/ai/recipes/`): `openai`, `zhipu`,
`llama-server`, `voyage`, `minimax`, `zeroentropyai`, `ollama`, `dashscope`.

## Migration Steps

### 1. Edit config.json

```json
{
  "embedding_model": "newprovider:newmodel",
  "embedding_dimensions": 1536,
  "provider_base_urls": {
    "newprovider": "http://api-url/v1"
  }
}
```

**CRITICAL:** `gbrain config set embedding_model` writes the DB plane. The
embed pipeline reads the file plane (`~/.gbrain/config.json`). For Postgres
engines, `config set` is silently a no-op. Always edit the file directly.

### 2. Set API key

Each recipe specifies its auth env var. Run `gbrain providers list` to check.

| Provider | Required env var | Optional |
|----------|-----------------|----------|
| `openai` | `OPENAI_API_KEY` | — |
| `zhipu` | `ZHIPUAI_API_KEY` | — |
| `llama-server` | — | `LLAMA_SERVER_API_KEY`, `LLAMA_SERVER_BASE_URL` |
| `voyage` | `VOYAGE_API_KEY` | — |
| `zeroentropyai` | `ZEROENTROPY_ACCESS_KEY` | — |

### 3. SQL migration (dimension change only)

If same dimensions: skip. `gbrain embed --stale` auto-detects signature drift.

If dimensions differ:

```sql
BEGIN;
DROP INDEX IF EXISTS idx_chunks_embedding;
UPDATE content_chunks SET embedding = NULL, embedded_at = NULL;
ALTER TABLE content_chunks ALTER COLUMN embedding TYPE vector(NEW_DIMS);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding
  ON content_chunks USING hnsw (embedding vector_cosine_ops);
COMMIT;
```

### 4. Embed

```bash
gbrain embed --stale --dry-run
gbrain embed --stale --batch-size 128 --max-concurrent 4
```

### 5. Verify

```bash
gbrain doctor --fast
# Expected: embedding_width_consistency check green
```

## Provider-Specific Notes

### llama-server (local)

Start command (copy-paste ready):

```bash
unset LLAMA_API_KEY
llama-server \
  --host 127.0.0.1 --port 18088 \
  --embeddings --pooling mean \
  --model /path/to/model.gguf \
  --alias my-model-1536 \
  --ctx-size 8192 \
  -b 8192 -ub 8192 \
  --n-gpu-layers 99
```

**GOTCHAS:**
- **API key mismatch:** `llama-server` reads `LLAMA_API_KEY` from env. gbrain's
  recipe checks `LLAMA_SERVER_API_KEY`. If `LLAMA_API_KEY` is set, all requests
  must include it, but gbrain won't send it. Solution: always `unset LLAMA_API_KEY`
  before starting, OR set `LLAMA_SERVER_API_KEY` to the same value.
- **Batch size:** Server auto-clamps `-b` to `-ub` if `-b > -ub`. Set both to
  the same value. Must cover the largest chunk in your brain; for brains with
  wiki articles >2000 tokens, set both to `--ctx-size`.
- **Model pool:** Not needed for embedding servers; gbrain uses the model in
  `embedding_model` config field, not the server's model list.

### Zhipu (智谱 AI)

- Recipe: `zhipu`, models: `embedding-3` (Matryoshka, supports 256/512/1024/2048d)
- Default dims: 1024 (HNSW-compatible; 2048 exceeds pgvector HNSW 2000-dim cap)
- Auth: `ZHIPUAI_API_KEY` (same value as GLM_API_KEY from Z.AI Coding Plan)
- Endpoint: `https://open.bigmodel.cn/api/paas/v4`
- Cost: ~¥0.7/1M tokens.
- **Balance trap:** Large brains (182K chunks) cost ~¥7. If account balance is
  insufficient, all embedding calls fail with "余额不足". Test before full run:
  ```bash
  gbrain providers test --model zhipu:embedding-3 --type embedding
  ```
- **Env persistence:** Add `ZHIPUAI_API_KEY=*** to `~/.hermes/.env`.

### OpenAI

- Recipe: `openai`, models: `text-embedding-3-large` (256/1024/3072d),
  `text-embedding-3-small` (512/1536d), `text-embedding-ada-002` (1536d)
- Auth: `OPENAI_API_KEY`
- Cost: ~$0.13/1M tokens for 3-small, $0.13/1M tokens for 3-large
- 3072d for 3-large exceeds pgvector HNSW 2000-dim cap → exact scan fallback

## Troubleshooting Table

| Symptom | Cause | Fix |
|---------|-------|-----|
| "Invalid API Key" (llama-server) | LLAMA_API_KEY in env, gbrain sends none | `unset LLAMA_API_KEY` before start |
| "input (N) too large" (llama-server) | Batch/ubatch < chunk token count | Increase `-b` and `-ub` |
| "余额不足" (Zhipu) | Insufficient GLM account balance | Recharge or switch to free/local |
| "Cannot connect to API" | Server not running / wrong URL | Check `lsof -ti:18088`, verify `provider_base_urls` |
| 0 embedded after full run | All chunks failed | Check gbrain embed stderr output |
| `config set` rejected | Postgres file-plane vs DB-plane | Edit `~/.gbrain/config.json` directly |
| gbrain doctor shows wrong dims | Config changed but SQL migration not run | Run the ALTER TABLE migration |
