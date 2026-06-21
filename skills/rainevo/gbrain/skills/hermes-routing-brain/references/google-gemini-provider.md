# Google Gemini Provider Routing & Troubleshooting

> 诊断"google-gemini-cli" provider 的 429、配额、端点差异问题。

## 架构概要

Hermes 中有两条 Google Gemini 模型路径：

| Provider 名 | 认证方式 | 后端端点 | 用途 |
|---|---|---|---|
| `google-gemini-cli` | OAuth (PKCE) | `cloudcode-pa.googleapis.com` | Code Assist 编码助手 |
| `gemini` | API Key (`GOOGLE_API_KEY`) | `generativelanguage.googleapis.com` | Google AI Studio / Gemini API |

**两个后端彼此独立**，OAuth token 只在 Code Assist 端有效，无法跨用。

## Code Assist (google-gemini-cli) 诊断

### 查当前 tier 和可用模型

```python
from agent.google_oauth import get_valid_access_token
from agent.google_code_assist import resolve_project_context

token = get_valid_access_token()
ctx = resolve_project_context(token)
print(f"Tier: {ctx.tier_id}")          # "standard-tier" or "g1-pro-tier"
print(f"Project: {ctx.project_id}")    # GCP project id
```

### 查配额（/gquota）

```
hermes chat -q "/gquota"
```

或通过 API：

```python
from agent.google_oauth import get_valid_access_token
from agent.google_code_assist import retrieve_user_quota

token = get_valid_access_token()
buckets = retrieve_user_quota(token)
for b in buckets:
    print(f"{b.model_id} ({b.token_type}): {b.remaining_fraction*100:.0f}% remaining, resets {b.reset_time_iso}")
```

### 常见问题

| 症状 | 原因 | 解决 |
|---|---|---|
| HTTP 429 "quota exhausted" | 标准版分钟级限流 (~10 RPM) | 等待 ~1 分钟自动恢复；或升级到 g1-pro-tier |
| HTTP 429 且 `remainingFraction=0` | 日额度耗尽 | 等待 resetTime 重置 |
| 模型调用 404 | 该模型在后端未部署 | Code Assist 可用模型列表见 quota buckets |
| OAuth token 过期 | 7 天有效期 | Hermes 自动刷新（谷歌 OAuth refresh token） |

### 升级到 g1-pro-tier

前提：GCP 项目已启用 billing（`rosy-aloe-17r50`）。

```python
from agent.google_oauth import get_valid_access_token
from agent.google_code_assist import onboard_user

token = get_valid_access_token()
result = onboard_user(token, tier_id="g1-pro-tier", project_id="rosy-aloe-17r50")
```

Google One AI Pro 订阅者可用此方法升级 Code Assist 到付费 tier，获得更高或无限的请求额度。

## AI Studio (gemini provider) 接入

需要 **API Key**（从 aistudio.google.com/apikey 创建），Google One AI Pro 订阅者的 API Key 自动获得高级额度。

```yaml
# config.yaml
model:
  default: gemini-2.5-pro
  provider: gemini

# .env
GOOGLE_API_KEY=your_key_here
```

### 可用模型（AI Studio 端）

- `gemini-2.5-pro` — 最强推理
- `gemini-2.5-flash` — 快速推理
- `gemini-2.5-flash-lite` — 最轻量
- `gemini-2.0-flash` — 旧版快速
- `gemini-1.5-pro` — 长上下文

### OAuth 的局限性

`google-gemini-cli` 的 OAuth token **scope 仅限于 Code Assist**，无法用于 AI Studio API。试图用 Bearer token 调 `generativelanguage.googleapis.com` 会返回：

```
ACCESS_TOKEN_SCOPE_INSUFFICIENT
```

如果需要 OAuth + AI Studio 级别额度，必须**升级 Code Assist tier**。
