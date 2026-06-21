# gbrain 源码修改记录：DeepSeek Anthropic 端点集成

> 2026-06-21 发现 DeepSeek 官方支持 Anthropic Messages API，修改 gbrain 源码以支持使用此端点。

## 背景

gbrain 的 `toolLoop` 深度依赖 Anthropic 消息格式（`tool_use` blocks）。DeepSeek 提供了 Anthropic 兼容端点 `https://api.deepseek.com/anthropic`，可直接替代原生 Anthropic API。但 gbrain 源码对 `native-anthropic` provider 的 base URL 写死为 `api.anthropic.com`，且定价表缺少 `anthropic:deepseek-v4-*` 条目。

## 修改文件清单

### 1. `src/core/ai/gateway.ts` — Anthropic client 支持自定义 baseURL

**问题**：`createAnthropic({ apiKey })` 未传 `baseURL`，默认连 `api.anthropic.com`。

**修改**：在两处 `case 'native-anthropic'` 分支（~行 2140 和 ~行 2512）增加 baseURL 读取：

```typescript
// 原代码：
return createAnthropic({ apiKey }).languageModel(modelId);

// 修改后：
const baseURL = cfg.base_urls?.['anthropic'];
return createAnthropic({ apiKey, ...(baseURL ? { baseURL } : {}) }).languageModel(modelId);
```

**定位**：
- `instantiateChat()` 函数（chat 和 expansion 两个场景各一处）
- cfg.base_urls 来自 `provider_base_urls` gbrain 配置

### 2. `src/core/model-pricing.ts` — 定价表补 deepseek v4 条目

**问题**：`CANONICAL_PRICING` 表中没有 `anthropic:deepseek-v4-pro` 等条目，触发 `no pricing entry` 错误。

**修改**：在 `CANONICAL_PRICING` 末尾（deepseek 区块之后）添加：

```typescript
'anthropic:deepseek-v4-pro':  { input: 0.14, output: 0.28 },
'anthropic:deepseek-v4-flash': { input: 0.07, output: 0.14 },
'deepseek:deepseek-v4-pro':  { input: 0.14, output: 0.28 },
'deepseek:deepseek-v4-flash': { input: 0.07, output: 0.14 },
```

### 3. `src/core/budget/budget-tracker.ts` — `canonicalLookup` 兜底（已有独立文档）

见 `references/skillopt-pricing-fix-2026-06-21.md`。

## DeepSeek Anthropic 端点验证结果

| 能力 | 状态 |
|---|---|
| 普通 Chat（text blocks） | ✅ 完全支持 |
| Streaming | ✅ 完全支持 |
| Tool Calling（tool_use / tool_result） | ✅ 完全支持，含 `disable_parallel_tool_use` |
| 推理（thinking blocks） | ✅ 支持 |
| max_tokens / temperature / top_p / stop_sequences | ✅ 完全支持 |
| System Prompt | ✅ 完全支持 |
| x-api-key 认证 | ✅ 完全支持 |
| cache_control | ❌ 忽略（不支持） |
| Image 输入 | ❌ 不支持 |

## 验证命令

```bash
# 普通对话
curl -s https://api.deepseek.com/anthropic/v1/messages \
  -H "x-api-key: $ANTHROPIC_API_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "Content-Type: application/json" \
  -d '{"model":"deepseek-v4-pro","max_tokens":50,"messages":[{"role":"user","content":[{"type":"text","text":"say hi"}]}]}'

# 工具调用
curl -s https://api.deepseek.com/anthropic/v1/messages \
  -H "x-api-key: $ANTHROPIC_API_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "Content-Type: application/json" \
  -d '{"model":"deepseek-v4-pro","max_tokens":200,"messages":[{"role":"user","content":[{"type":"text","text":"Use get_weather for Beijing"}]}],"tools":[{"name":"get_weather","description":"Get weather","input_schema":{"type":"object","properties":{"location":{"type":"string"}},"required":["location"]}}],"tool_choice":{"type":"auto"}}'
```

预期响应格式：
```json
{
  "id": "...",
  "type": "message",
  "role": "assistant",
  "model": "deepseek-v4-pro",
  "content": [
    {"type": "thinking", "thinking": "...", "signature": "..."},
    {"type": "text", "text": "I need to check the weather..."},
    {"type": "tool_use", "id": "...", "name": "get_weather", "input": {"location": "Beijing"}}
  ],
  "stop_reason": "tool_use",
  "usage": {"input_tokens": ..., "output_tokens": ...}
}
```
