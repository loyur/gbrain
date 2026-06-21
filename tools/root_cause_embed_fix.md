# Ollama/llama-server Embedding 故障根因分析 & 完整修复方案

## 1. 问题复现

```
curl http://127.0.0.1:11434/v1/embeddings \
  -d '{"model":"gte-qwen2-1.5b","input":"hello"}'
→ {"error":{"message":"tokenize error: {\"error\":{\"message\":\"Invalid API Key\",\"type\":\"authentication_error\",\"code\":401}}"}}
```

## 2. 根因分析

### 根因：LLAMA_API_KEY 环境变量污染

**问题不是 "Invalid API Key" 字面上的 API key 无效**，而是：

1. 用户环境中设置了 `LLAMA_API_KEY` 环境变量（来源：`~/.hermes/config.yaml` 中 `llama` provider 的 `key_env: LLAMA_API_KEY` 配置，由 Hermes 凭据管理器导出到环境）。通过 `ps ewww 87133` 和 `ps ewww 34099` 均确认该变量存在于 Ollama 主进程和 llama-server 子进程中。

2. Ollama v0.30.9 自带的 `llama-server`（版本 `4988f6e86`，2026-06-18 构建）支持 `--api-key` 参数，并读取 `LLAMA_API_KEY` 环境变量作为默认 API key。当该变量存在时，llama-server **自动开启 API key 认证**，所有 HTTP 端点（包括 `/v1/embeddings`、`/v1/chat/completions`）都需要 `Authorization: Bearer <key>` 头。

3. Ollama 主进程（port 11434）收到 `/v1/embeddings` 请求后，将其转发给子进程 llama-server（port 50428）。但 Ollama **不会转发 `Authorization` 头**——它完全不知道子进程开启了 API key 认证。

4. 实验结果验证：
   - **直接调用子进程 llama-server（port 50428）带 `LLAMA_API_KEY` 头 → ✓ 成功返回 1536 维 embedding**
   - **直接调用子进程 llama-server 不带认证头 → ✗ 返回 401 Invalid API Key**
   - **通过 Ollama 代理（port 11434）即使携带 `Authorization` 头 → ✗ 失败**
   - **通过 Ollama 代理不带认证头 → ✗ 失败**

5. Ollama 将子进程的 401 错误包装为 `tokenize error: {"error":{"message":"Invalid API Key",...}}`，看起来像 tokenizer 问题，实际上是认证错误。

### "Invalid API Key" 是假报错的本质原因

这个错误信息准确反映了认证失败——"API key 不对"。但它让人迷惑的原因：

- **不是 tokenizer 崩溃**：错误被包装成 `tokenize error` 是 Ollama 的表层处理，底层是 HTTP 401
- **不是 GGUF 文件损坏**：GGUF 文件完好，pooling_type=3 (LAST) 已设且正确
- **不是 Ollama 配置问题**：Ollama 本身工作正常，只是它不知道子进程有认证
- **真实原因**：环境中存在 `LLAMA_API_KEY`，llama-server 自动启用认证，Ollama 无法传递认证头

## 3. 数据流图

```
用户请求 /v1/embeddings
    ↓
Ollama (127.0.0.1:11434)  ← 不会转发 Authorization 头
    ↓
llama-server (127.0.0.1:50428) ← 环境中 LLAMA_API_KEY 已设 → 要求认证
    ↓
401 Invalid API Key → Ollama 包装为 tokenize error → 返回给用户
```

## 4. 修复方案

### 方案 A（推荐）：使用独立 llama-server 绕过 Ollama 代理

**思路**：启动独立的 brew llama-server（v9630）在端口 18088，不通过 Ollama 代理，`unset LLAMA_API_KEY` 后启动即可避免认证问题。

**步骤**：

```bash
# 1. 停止通过 Ollama 管理的 embedding 模型（让 Ollama 卸载它）
curl -X POST http://127.0.0.1:11434/api/generate \
  -d '{"model":"gte-qwen2-1.5b","keep_alive":0}'
curl -X POST http://127.0.0.1:11434/api/generate \
  -d '{"model":"gte-Qwen2-1.5B-instruct-Q4_K_M-1536","keep_alive":0}'

# 2. 启动独立 llama-server（unset LLAMA_API_KEY 避免认证）
unset LLAMA_API_KEY; /opt/homebrew/bin/llama-server \
  -m /Users/loyuruan/.openclaw/workspace/model/ollama/models/blobs/sha256-112194742b0a8506aa41c91b4613846f2adfde87f4ffe6a42dbe919c788a83a7 \
  --port 18088 \
  --host 127.0.0.1 \
  --embedding \
  --pooling last \
  --flash-attn auto \
  -ngl 99 \
  -c 8192 \
  -b 8192 \
  -ub 8192 \
  --alias gte-Qwen2-1.5B-instruct-Q4_K_M-1536 \
  --no-web-ui

# 参数说明：
# --pooling last    → 与 GGUF 中 qwen2.pooling_type=3 (LAST) 一致
# --flash-attn auto → brew 版 v9630 使用 --flash-attn auto 格式（非 -fa 短标志）
# -c 8192          → 与轻量 embedding 模型匹配
# -ngl 99          → 全部层加载到 GPU（Metal）
# --embedding      → 启用 embedding 模式
```

**验证**：
```bash
# 不带任何认证头
curl http://127.0.0.1:18088/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"input":"hello"}'

# 预期返回：{"data":[{"embedding":[-0.0268, ...], "index":0, "object":"embedding"}], ...}

# 检查 model 列表
curl http://127.0.0.1:18088/v1/models
```

**更新 gbrain 配置**：
编辑 `~/.gbrain/config.json`：
```json
{
  "embedding_model": "llama-server:gte-Qwen2-1.5B-instruct-Q4_K_M-1536",
  "provider_base_urls": {
    "llama-server": "http://127.0.0.1:18088/v1"
  },
  ...
}
```

**优势**：
- 完全控制 llama-server 参数
- 无认证开销
- 可设置正确的 pooling type
- 不依赖 Ollama 的转发行为

**风险**：
- 需要额外进程管理（可添加到 launchd/开机启动）
- 与 Ollama 管理的模型共享 GPU 显存（1.1GB 模型占用约 1.5-2GB VRAM）

---

### 方案 B（不推荐但理论上可工作）：为 Ollama 的 llama-server 提供有效 API key

**思路**：在 `~/.hermes/config.yaml` 中为 `llama` provider 配置的 API key 实际是有效的（llama-server 会验证）。让 gbrain 通过 Ollama 时在请求头中携带正确的 API key。

但实验证明 Ollama **不转发 Authorization 头**，所以此方案不可行。除非修改 Ollama 源码或在 Ollama 代理层做中间人代理。

❌ **结论：此方案不可行**

---

### 方案 C（临时）：`unset LLAMA_API_KEY` 后重启 Ollama

**思路**：在 shell 中 `unset LLAMA_API_KEY` 再启动 Ollama，子进程就不会继承该变量。

```bash
# 完全退出 Ollama
osascript -e 'quit app "Ollama"'

# 在新环境中启动（不带 LLAMA_API_KEY）
launchctl setenv LLAMA_API_KEY ""  # 或从 launchctl 环境删除
open /Applications/Ollama.app
```

**缺点**：
- Hermes 的 `llama` provider 可能依赖此环境变量
- 重启后其他进程可能重新设置该变量
- 仅是暂缓解，可能被 Hermes 凭据管理器重新设置

---

### 方案 D（Ollama 层面镜像）：让 Ollama 的 llama-server 启动时不设 API key

如果 Ollama 有计划可以传递 `--api-key ""` 参数给子进程以禁用认证。但当前 Ollama v0.30.9 没有这个能力。

---

## 5. 推荐方案详细实施（方案 A + Heres 进程管理）

### 5.1 停止 Ollama 托管的 embedding 模型

```bash
# 让 Ollama 卸载 embedding 模型
ollama stop gte-qwen2-1.5b
ollama stop gte-Qwen2-1.5B-instruct-Q4_K_M-1536
```

### 5.2 验证 GGUF 文件 pooling type

```bash
python3 -c "
from gguf import GGUFReader
r = GGUFReader('/Users/loyuruan/.openclaw/workspace/model/ollama/models/blobs/sha256-112194742b0a8506aa41c91b4613846f2adfde87f4ffe6a42dbe919c788a83a7')
if 'qwen2.pooling_type' in r.fields:
    val = r.fields['qwen2.pooling_type'].parts[0][0]
    print(f'pooling_type: {val} ({[\"none\",\"mean\",\"CLS\",\"LAST\"][val]})')
"
# 预期输出：pooling_type: 3 (LAST)
```

### 5.3 启动独立 llama-server

使用 Hermes 的长期进程管理或 launchd：

创建 `~/Library/LaunchAgents/com.llama-server.embedding.plist`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.llama-server.embedding</string>
    <key>ProgramArguments</key>
    <array>
        <string>/opt/homebrew/bin/llama-server</string>
        <string>-m</string>
        <string>/Users/loyuruan/.openclaw/workspace/model/ollama/models/blobs/sha256-112194742b0a8506aa41c91b4613846f2adfde87f4ffe6a42dbe919c788a83a7</string>
        <string>--port</string>
        <string>18088</string>
        <string>--host</string>
        <string>127.0.0.1</string>
        <string>--embedding</string>
        <string>--pooling</string>
        <string>last</string>
        <string>--flash-attn</string>
        <string>auto</string>
        <string>-ngl</string>
        <string>99</string>
        <string>-c</string>
        <string>8192</string>
        <string>-b</string>
        <string>8192</string>
        <string>-ub</string>
        <string>8192</string>
        <string>--no-web-ui</string>
        <string>--alias</string>
        <string>gte-Qwen2-1.5B-instruct-Q4_K_M-1536</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>LLAMA_API_KEY</key>
        <string></string>
    </dict>
    <key>KeepAlive</key>
    <true/>
    <key>RunAtLoad</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/tmp/llama-server-embedding.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/llama-server-embedding.err</string>
</dict>
</plist>
```

加载并启动：
```bash
launchctl load ~/Library/LaunchAgents/com.llama-server.embedding.plist
```

### 5.4 更新 gbrain 配置

文件：`~/.gbrain/config.json`

```json
{
    "engine": "postgres",
    "database_url": "postgresql://loyu@localhost:5432/gbrain",
    "openai_api_key": "",
    "embedding_model": "llama-server:gte-Qwen2-1.5B-instruct-Q4_K_M-1536",
    "embedding_dimensions": 1536,
    "provider_base_urls": {
        "llama-server": "http://127.0.0.1:18088/v1"
    },
    ...
}
```

### 5.5 验证 embedding 正常工作

```bash
# 1. 验证独立 llama-server 响应（无认证头）
curl -s http://127.0.0.1:18088/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"input":"hello world"}' | python3 -c "
import sys, json
data = json.load(sys.stdin)
dims = len(data['data'][0]['embedding'])
print(f'✓ Embedding working! dim={dims}')
"

# 2. 验证 gbrain 可正常 embed
gbrain embed --stale --batch-size 8 --max-concurrent 1 2>&1 | tail -20

# 3. 验证模型元数据
curl -s http://127.0.0.1:18088/v1/models | python3 -m json.tool
```

## 6. 风险边界

| 风险 | 影响 | 缓解 |
|---|---|---|
| 与 Ollama 管理的其他模型争 GPU 显存 | embedding 模型 1.1GB Q4_K_M + overhead ~2GB | Mac M 系列统一内存充足，Ollama 的 27B 模型在另一端口（18085） |
| llama-server 进程崩溃 | embedding 中断 | launchd 的 KeepAlive=true 自动重启 |
| gbrain 写入操作继续失败 | 新 page/chunk 无法索引 | 配置更新后立即生效，无需重启 gbrain |
| launchd plist 路径变化 | 开机自启失效 | blob 路径在 Ollama 内部管理，删除重 pull 后 digests 变化；建议用软链接或记录 hash |
| Hermes 的 `llama` provider 仍依赖 `LLAMA_API_KEY` | 不影响 gbrain embedding | 仅影响 Hermes 的 chat model 路由，不影响独立 embedding server |

## 7. 附录：实验数据

### 进程关系（截至 2026-06-20）
```
Ollama app (PID 87126)
  └── ollama serve (PID 87133, port 11434)
       └── llama-server (PID 34099, port 50428) → serving gte-Qwen2 (1.1GB blob)
Brew llama-server (PID 38429, port 18085) → serving qwen27b (27B, completion only)
```

### 关键版本
- Ollama: v0.30.9
- Ollama-bundled llama-server: v1 (4988f6e86), 2026-06-18 build for Darwin arm64
- Brew llama-server: v9630 (8ed274ef4), Darwin arm64
- Model: gte-Qwen2-1.5B-instruct, Q4_K_M, 1536d

### 环境变量证据
```
Ollama 主进程 (PID 87133): 环境中有 LLAMA_API_KEY=***
llama-server 子进程 (PID 34099): 继承 LLAMA_API_KEY=***
```

### 关键测试结果
```
Direct llama-server + Authorization: Bearer <LLAMA_API_KEY> → SUCCESS (dim=1536)
Direct llama-server + no auth header                    → 401 Invalid API Key
Direct llama-server + Authorization: Bearer <API_SERVER_KEY> → 401 Invalid API Key
Through Ollama proxy + Authorization: Bearer <LLAMA_API_KEY> → 401 (Ollama 不转发头)
Through Ollama proxy + no auth header                    → 401
Ollama native /api/embed                                  → model '' not found
```
