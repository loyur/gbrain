# 白虎 Provider 迁移：本地代理 → openai-codex OAuth

**日期：** 2026-06-13
**技能：** `hermes-config-mgmt` > `Provider 迁移：本地代理 → 原生 Provider`

## 背景

白虎角色（agentId: baihu, profile: baihu）原配置走 `openai-api` provider + 本地 codex 代理 `127.0.0.1:8787`。

**原配置（已废弃）：**
```yaml
model:
  default: gpt-5.3-codex-spark
  provider: openai-api
  base_url: http://127.0.0.1:8787/v1
  api_mode: codex_responses
```

本地 codex 代理返回 HTTP 401（token 过期或不完整）。

## 迁移后配置

```yaml
model:
  default: gpt-5.3-codex-spark
  provider: openai-codex
```

关键点：
- Provider 从 `openai-api` 切换为 `openai-codex`（Hermes 内置，走 `auth.json` 中的 OAuth 令牌）
- 移除 `base_url`、`api_mode`（原生 Provider 不依赖本地代理）
- 模型名保持 `gpt-5.3-codex-spark`（用户要求）
- 朱雀已在用相同 provider（`openai-codex`），凭证已存在

## 验证

成功：`hermes --profile baihu chat` → 正常响应。

## 影响

- 本地 codex 代理 `127.0.0.1:8787` 不再被 Hermes 使用（端口仍开但空闲）
- 与朱雀共享同一个 OAuth 认证路径
