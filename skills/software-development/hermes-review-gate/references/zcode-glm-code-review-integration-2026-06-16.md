# ZCode / GLM-5.2 Code Review Integration

> 研究结论（2026-06-16）：zcode 桌面版可直调 GLM-5.2 做 code review。CLI 有配置兼容问题，但 Anthropic 兼容 API 可直接使用。

## 可用方案

### 方案 A：Direct Anthropic API（推荐，已验证可通）

```bash
curl -s -X POST "https://open.bigmodel.cn/api/anthropic/v1/messages" \
  -H "x-api-key: $GLM_API_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "content-type: application/json" \
  -d '{
    "model": "GLM-5.2",
    "max_tokens": 2000,
    "messages": [{"role": "user", "content": "Review this code diff: <diff>"}]
  }'
```

- **Endpoint**: `https://open.bigmodel.cn/api/anthropic/v1/messages`
- **Model**: `GLM-5.2`（1M context，适合大 diff）或 `GLM-5-Turbo`（200K context，带 reasoning）
- **Protocol**: Anthropic Messages API（非 OpenAI）
- **Auth**: `x-api-key` header，key 从 zcode desktop 的 credentials 提取
- **Response**: 标准 Anthropic format（`content[].text`, `stop_reason`, `usage`）
- **已验证**: ✅ 返回正常，含 `stop_reason: "end_turn"`

### 方案 B：zcode CLI headless（待修）

zcode CLI 二进制路径：
```
/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs
```

CLI 命令：
```bash
node /Applications/ZCode.app/Contents/Resources/glm/zcode.cjs --prompt "..." --attach <file> --mode plan --json
```

当前问题：CLI 报 "Model config is missing" 即使 `~/.zcode/cli/config.json` 已配 provider。可能与 config 版本兼容有关。

### 方案 C：OpenCode CLI（已有）

```bash
opencode run "review this diff: ..."
```

注意：OpenCode 1.16.2 已装但超时（provider 配置不匹配）。

## API Key 来源

从 zcode desktop 提取：
```
~/.zcode/v2/config.json → provider.builtin:bigmodel-coding-plan.options.apiKey
```

当前 key：`b95db8ee48224805a5b35688e6819077.RyobZ8E2COw8QOsU`（49 字符）

## 定价

Z.AI Coding Plan：
| 计划 | 月价 | 5小时额度 |
|---|---|---|
| Lite | $18 | ~80 prompts |
| Pro | $72 | ~400 prompts |
| Max | $160 | ~1600 prompts |

## 落地路径

1. **Phase 1**：写 `scripts/glm_review.sh`（curl 调 GLM-5.2），作为 codex FAil 的 fallback review
2. **Phase 2**：稳定后对调角色，GLM-5.2 成 high tier 主 reviewer
3. **Phase 3**（可选）：GLM-4.5-Air 做 opencode PASS 后的非阻塞二次 AI review
