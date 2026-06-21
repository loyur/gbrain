---
name: gbrain-local-embedding
description: 配置维护本地 llama-server embedding、LLAMA_API_KEY 坑、gbrain gateway.ts preflight 修复
triggers:
  - "本地 embedding"
  - "llama-server embedding"
  - "gbrain embedding 配置"
  - "Invalid API Key llama-server"
  - "user_provided_model_unset"
mutating: true
---

# 本地 Embedding 配置

## 架构

- llama-server（port 18088），模型 `gte-Qwen2-1.5B-instruct-Q4_K_M-1536`（1536d）
- gbrain `embedding_model: "llama-server:<model-id>"`, `embedding_dimensions: 1536`
- `provider_base_urls: {"llama-server": "http://127.0.0.1:18088/v1"}`

## 用户偏好

主公偏好本地 embedding 优先于云端 API。即使本地需改源码（gateway.ts preflight），代价低于外部 API 依赖。

## 坑

### `LLAMA_API_KEY` 环境变量覆盖 `--api-key`

- **症状**：llama-server 所有 API 端点返回 `401 Invalid API Key`，但 `/v1/models` 正常
- **根因**：shell 环境中 `LLAMA_API_KEY` env var（来自 brew 或 shell 配置）覆盖了 `--api-key` 参数
- **修复**：启动前必须 `unset LLAMA_API_KEY`

### gbrain gateway.ts preflight 阻断

- **症状**：`gbrain embed --all` 返回 `user_provided_model_unset`
- **根因**：`src/core/ai/gateway.ts` 的 `diagnoseEmbedding()` 在 `user_provided_models: true + models: []` 时无条件拒绝
- **修复**（方案 B，已验证）：加 `modelStr === DEFAULT_EMBEDDING_MODEL` 判断后才拒绝
