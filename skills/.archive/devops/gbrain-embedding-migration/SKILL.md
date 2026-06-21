---
name: gbrain-embedding-migration
description: 切换 gbrain 嵌入提供商的操作流程（config→SQL→embed→verify）及常见陷阱
triggers:
  - "switch embedding model"
  - "gbrain embedding provider"
  - "llama-server embedding"
  - "embedding migration"
  - "change embedding dimensions"
tools:
  - gbrain
  - psql
mutating: true
---

# gbrain Embedding Migration

Switching gbrain embedding providers on an existing Postgres brain. Covers the
config, SQL migration, provider-specific notes, and common failure modes.

See `references/embedding-provider-migration.md` for the full reference with
provider-specific recipes for llama-server, Zhipu, OpenAI, and a troubleshooting table.

## Quick Recipe

```bash
# 1. Edit ~/.gbrain/config.json: embedding_model, embedding_dimensions, provider_base_urls
# 2. If dimensions changed: run SQL migration (see reference)
# 3. Ensure provider API key is set in env
# 4. Run embed
gbrain embed --stale --batch-size 128 --max-concurrent 4
# 5. Verify
gbrain doctor --fast
```

## Common Pitfalls

- **`gbrain config set embedding_model` is a no-op** for Postgres. Edit
  `~/.gbrain/config.json` directly.
- **API key env var mismatch:** llama-server reads `LLAMA_API_KEY` from env but
  gbrain's recipe checks `LLAMA_SERVER_API_KEY`. Always `unset LLAMA_API_KEY`
  before starting the server to avoid auth errors.
- **Batch size too small:** llama-server chunks > `-b` token limit fail silently.
  Set `-b` and `-ub` to at least `--ctx-size` value for safety.
- **Zhipu balance:** Test first with `gbrain providers test --model zhipu:embedding-3
  --type embedding` to verify sufficient credits.
