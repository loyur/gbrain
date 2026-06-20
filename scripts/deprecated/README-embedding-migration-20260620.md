# Deprecated — Embedding 迁移残留（2026-06-20）

以下 3 个脚本是 llama-server:18088 时代的 embedding 基础设施，2026-06-20
迁移到 Ollama:11434 托管后已无 launchd/cron 驱动，且硬编码了已不存在的
model 名 `hermes-embedding-gte-qwen2-1.5b-1536`，属于死代码。

归档保留以备查，不要重新启用。

- `localmodel_embedding_proxy.py` — 旧 embedding 代理（DEFAULT_MODEL 已失效）
- `localmodel_embedding_health.py` — 旧 embedding 健康检查（DEFAULT_MODEL 已失效）
- `gbrain_reembed_batch.py` — 旧批量 reembed（DEFAULT_MODEL 已失效）

迁移上下文见 `skills/local-imports/auto-evolution/references/ollama-embedding-replacement-2026-06-20.md`。
