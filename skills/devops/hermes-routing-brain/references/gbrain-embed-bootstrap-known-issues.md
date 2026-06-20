# Gbrain 本地 Embedding 基础设施踩坑记录

## 根因：LLAMA_API_KEY 环境变量覆盖 `--api-key` 参数

### 症状
- `llama-server --api-key not-needed ...` 启动后，`/v1/embeddings` 仍返回 `401 Invalid API Key`
- `ps aux` 显示 `--api-key not-needed` 在进程参数中，但请求仍然被拒
- `/v1/models` 端点正常工作（不校验 auth），但 `/v1/embeddings` / `/v1/chat/completions` 被拒

### 根因
shell 环境中有 `LLAMA_API_KEY` 环境变量（12 字符值），优先级高于 `--api-key`：
`环境变量 LLAMA_API_KEY` > `--api-key` 命令行参数

### 修复（3 选 1）

**方案 A（推荐）：unset 环境变量 + 脚本包装**
```bash
# 写启动脚本，第一行 unset
#!/usr/bin/env bash
unset LLAMA_API_KEY
exec llama-server \
  --host 127.0.0.1 --port 18088 --embeddings --pooling mean \
  --model ~/.hermes/models/gguf/gte-qwen2-1.5b-instruct/gte-Qwen2-1.5B-instruct-Q4_K_M.gguf \
  --alias gte-Qwen2-1.5B-instruct-Q4_K_M-1536 \
  --ctx-size 8192 -b 8192 -ub 8192 --n-gpu-layers 99 \
  --api-key not-needed

# 通过脚本启动
bash /tmp/start_llama_embed_server.sh
```

**方案 B：Before gbrain embed，先 unset**
```bash
unset LLAMA_API_KEY; cd ~/.hermes; gbrain embed --all --batch-size 128 --max-concurrent 4
```

**方案 C：terminal background 启动服务器时带 unset**
```
terminal(background=true, command="unset LLAMA_API_KEY; bash /tmp/start_llama_embed_server.sh")
```

## gbrain 自动启动服务器行为

`gbrain embed --all` 运行时，如果检测到 llama-server recipe 配置了但服务器未在监听，会**自动启动新的 llama-server**。这个自动启动的实例继承父进程环境变量（包括 `LLAMA_API_KEY`）。

### 修复策略
- **先启动自定义服务器**（带 `unset LLAMA_API_KEY` + `--api-key not-needed`）
- 然后运行 `gbrain embed`，gbrain 检测到端口已被占用→复用已有服务器
- 如果仍 auto-launch（参数不同），说明终端工具的 bash wrapper 改了进程环境

### 验证命令
```bash
# 直接测试 embedding 端点（不带任何 auth header）
curl -s http://127.0.0.1:18088/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"input":"测试","model":"gte-Qwen2-1.5B-instruct-Q4_K_M-1536"}'
# 期望：{"model":"...","object":"list","data":[{"embedding":[...]}]}
```

## Embedding 后端切换完整工作流

### 1. 修复 preflight（仅首次）
修改 `gateway.ts` L707-L721 的 `diagnoseEmbedding()`，放行用户已配置模型的场景

### 2. 切配置
```bash
gbrain config set embedding_model "llama-server:gte-Qwen2-1.5B-instruct-Q4_K_M-1536"
gbrain config set embedding_dimensions 1536
```

### 3. DB 列迁移
```sql
UPDATE content_chunks SET embedding = NULL;
ALTER TABLE content_chunks ALTER COLUMN embedding TYPE vector(1536);
```

### 4. 启动服务器 + embed
```bash
unset LLAMA_API_KEY; bash /tmp/start_llama_embed_server.sh &
sleep 8
unset LLAMA_API_KEY; cd ~/.hermes; gbrain embed --all --batch-size 128 --max-concurrent 4
```

### 5. 验证
```bash
psql -d "postgresql://loyu@localhost:***@localhost:5432/gbrain" -c \
  "SELECT COUNT(*) FILTER (WHERE embedding IS NOT NULL) AS embedded FROM content_chunks;"
```

## 服务器持久化
当前 llama-server(18088) 通过脚本手动启动，重启后丢失。持久化需：
1. 启动脚本移至 `~/.hermes/scripts/`
2. 创建 launchd plist 或 cron @reboot 任务
3. 脚本第一行必须 `unset LLAMA_API_KEY`
