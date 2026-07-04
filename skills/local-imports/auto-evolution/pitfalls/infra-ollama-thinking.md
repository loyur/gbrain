# AE-21: qwen27b thinking/reasoning → baihu dispatcher "No reply: empty content"（2026-06-27 实战）

## 症状

qwen27b（以及所有基于 qwen35 架构的 27B MTP 模型）的 GGUF 内置 `thinking` capability。Ollama 0.30.9 自动检测 `` 标签，把模型输出提取到 API 响应的 `reasoning` 字段，`content` 字段为空字符串。Hermes 客户端读 `content` 看到空 → 报 `"No reply: the model returned empty content after retries and any fallback providers"` → 触发 fallback 链。

症状对（命中 3 个即可确认）：

1. Hermes CLI 报 `⚠️ No reply: the model returned empty content after retries and any fallback providers`
2. 直接 curl Ollama API 看到 `"content": ""` 且 `"reasoning": "Here's a thinking process..."`（或类似思考文本）
3. `ollama show <model>` 显示 `Capabilities: thinking`
4. 即使改 Modelfile 加 `PARAMETER enable_reasoning false` 也会报 `unknown parameter`（Ollama 0.30.9 不支持）
5. 用 `raw` 模式（`/api/generate` + `"raw": true`）能拿到完整的带 `` 标签的原始输出

## 根因

- qwen35 架构的 GGUF 在 metadata 中声明了 `thinking` capability（不可通过 Modelfile 覆盖）
- Ollama 0.30+ 尊重 GGUF metadata 的 `thinking` 标志，自动提取 `` 内容到 `reasoning` 字段
- 同一 GGUF blob 的不同 Modelfile 变体（`qwen27b:latest` / `qwen27b-test-nothink:latest` / `hermes-baihu-qwen36-27b-mtp:latest`）**全部共享此行为**——它们都用同一份 GGUF（sha256-4825c...）
- 此模型改为 `no-think` 方式运行只能在下游 Hermes 层处理，Ollama 层面无参数开关

## 修法/纪律

**baihu profile 模型优先级修正**：

- **不要**让 qwen27b 作为任何 profile 的 `default` 模型。Hermes 客户端每次调用先走 default，default 返回空 content 后触发 fallback，增加延迟（5-10min extra）且 fallback 不可靠。
- **推荐配置**：
  ```yaml
  model:
    default: deepseek-v4-flash
    max_tokens: 131072
    provider: opencode-go
  fallback_model:
    provider: ollama
    model: qwen27b
    max_tokens: 32768
  ```
  default 用开箱即用的 opencode-go 云端模型，qwen27b 仅作 fallback 兜底。

- **不推荐**（qwen27b 作 default 的旧配置——触发了本次故障）：
  ```yaml
  model:
    default: qwen27b
    provider: ollama
  fallback_model:
    provider: opencode-go
    model: kimi-k2.7-code
  ```

### 诊断 3 步（当 dispatcher 报 "No reply: empty content" 时）

1. **验证 qwen27b thinking**：`curl -sf http://127.0.0.1:11434/v1/chat/completions ...` → 若输出 `content: ''` 即命中
2. **检查 baihu profile 模型优先级**：`cat ~/.hermes/profiles/baihu/config.yaml | head -10` → 验证 default 不是 qwen27b
3. **检查 fallback provider 是否通畅**：`curl -sf --max-time 10` 验证 API 可达

### 预防——派工 brief 段

```markdown
## baihu 模型可用性前置检查
- [ ] default 模型不是 qwen27b（应至少为 opencode-go 的 deepseek-v4-flash 或 kimi-k2.7-code）
- [ ] qwen27b 仅在 fallback 位
- [ ] `opencode-go` 云 API 可达（curl opencode.ai 确认）
```

## 涉及文件（已修复）

- `profiles/baihu/config.yaml` — 交换 default/fallback 优先级
- 修法在 AE-21 文档中，2026-06-30 才正式落地
