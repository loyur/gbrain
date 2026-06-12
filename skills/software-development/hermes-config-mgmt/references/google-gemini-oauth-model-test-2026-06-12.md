# Google Gemini OAuth — 实际模型可用性验证（2026-06-12）

## 验证环境

- Hermes provider: `google-gemini-cli`
- 后端: Cloud Code Assist（`cloudcode-pa.googleapis.com`）
- OAuth 账号: `ruanzeyu@gmail.com`（普通 Google 账号，非 Google Workspace）
- 验证方法: 对每个模型执行 `hermes --profile qinglong chat -q "回复OK"`，检查是否返回正常结果

## 测试结果

| 模型名 | 结果 | 耗时 | 说明 |
|--------|------|------|------|
| `gemini-3.1-pro-preview` | ✅ OK | ~66s | Pro 3.1 预览版，推理能力强 |
| `gemini-3-pro-preview` | ✅ OK | ~30s | Pro 预览版 |
| `gemini-3-flash-preview` | ✅ OK | ~6s | Flash 预览版，快速廉价 |
| `gemini-3.5-flash` | ❌ 404 | — | 需要 Google GA 渠道权限，普通账号不可用 |

## 关键发现

1. **`gemini-3.5-flash` 对普通 OAuth 账号不可用** — 返回 HTTP 404 `Requested entity was not found. is not available at cloudcode-pa.googleapis.com`。这是 Google 端的 GA 渠道权限控制，不是 Hermes 配置问题。

2. **`gemini-3-flash-preview` 是 Flash 系列的最佳替代** — 响应最快（6s vs pro 的 30-66s），适合作为青龙的日常模型。

3. **实际可用模型少于 `hermes_cli/models.py` 列表** — Provider 注册的模型列表并不保证全可用，最终取决于 Google 账号的权限层级。

## 更换模型的方法

```bash
hermes --profile <name> config set model.default <model-name>
```

不需要重启 gateway，新 session 即生效。
