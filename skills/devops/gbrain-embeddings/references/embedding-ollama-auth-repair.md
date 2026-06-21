# Ollama/llama-server Embedding 401 修复记录

## 问题

所有 embedding 请求通过 Ollama（port 11434）返回：
```json
{"error":{"message":"tokenize error: {\"error\":{\"message\":\"Invalid API Key\"}}","type":"invalid_request_error"}}
```

## 根因

1. `.env` 中设置了 `LLAMA_API_KEY=hermes-local`
2. Ollama GUI 启动时继承该环境变量
3. Ollama v0.30.9 的嵌入式 `llama-server` 检测到 `LLAMA_API_KEY` 后自动启用 API key 认证
4. 所有端点（`/v1/embeddings`、`/v1/chat/completions`）要求 `Authorization: Bearer ***`
5. Ollama 代理不转发 `Authorization` 头到子进程
6. 每次 embedding 请求收到 401，Ollama 包装为 `tokenize error`

## 修复

两步：

1. **重构认证变量名**（避免 Ollama 子进程识别）：
   - 所有 `.env` 文件：`LLAMA_API_KEY=hermes-local` → `HERMES_OLLAMA_KEY=hermes-local`
   - `config.yaml`：`key_env: LLAMA_API_KEY` → `key_env: HERMES_OLLAMA_KEY`（2 处）
   - 效果：`LLAMA_API_KEY` 不再存在于环境中 → 子进程不启用认证

2. **重启 Ollama**，从干净的环境启动：
   ```bash
   pkill -9 -f "Ollama.app"
   unset LLAMA_API_KEY
   env -u LLAMA_API_KEY open -a Ollama
   ```

## 验证

```bash
curl http://127.0.0.1:11434/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"model":"gte-qwen2-1.5b","input":"hello"}'
# → {"object":"list","data":[{"object":"embedding","embedding":[...]}]}
```

## 清理的冗余组件

- 独立 embedding llama-server（port 18088）— 用 brew 版独立启动的临时方案
- `hermes-gemma4-12b-sidecar` Ollama 模型 — 不再使用
- `smallcode-llama` provider（gemma12b, port 18113）— 无引用，配置已删

## 数据流（修复后）

```
用户请求 → Ollama (127.0.0.1:11434)
   ↓ (无 auth 要求，环境无 LLAMA_API_KEY)
llama-server 子进程 → 正常响应 embedding
```
