# zai Coding Plan 速率限制与凭证诊断参考

> 2026-06-29 实测。覆盖所有 GLM 模型 × 所有凭证组合的连通性诊断。

## 凭证结构现状

auth.json `credential_pool.zai` 当前有 2 条 entry：

| label | source | base_url | access_token | 当前状态 |
|---|---|---|---|---|
| `zcode-coding-plan` | manual | `open.bigmodel.cn/api/coding/paas/v4` | ✅ 有 | 429 速率限制（token 有效） |
| `GLM_API_KEY` | env:GLM_API_KEY | `api.z.ai/api/coding/paas/v4` | ❌ 空（env 未设） | 401 token 过期 |

相关环境变量：

| env var | 值状态 | 说明 |
|---|---|---|
| `GLM_API_KEY` | ❌ NOT SET | auth.json 指向此 env，但它不存在 |
| `ZHIPUAI_API_KEY` | ✅ SET | 与 zcode-coding-plan 同一 token |
| `ZHIPU_API_KEY` | ❌ 401 | 独立旧 key，已失效 |

## 模型-凭证-端点 × 状态矩阵

| 凭证 | 模型 | 端点 | HTTP | 含义 |
|---|---|---|---|---|
| zcode-coding-plan | glm-4.7 | `open.bigmodel.cn/api/coding/paas/v4` | 429 1302 | 速率限制 |
| zcode-coding-plan | glm-5.2 | 同上 | 429 1305 | 访问量过大 |
| zcode-coding-plan | glm-5-turbo | 同上 | 429 1302 | 速率限制 |
| ZHIPUAI_API_KEY | glm-4.7 | `open.bigmodel.cn/api/paas/v4` | 429 1113 | 该 endpoint 余额不足（不在 coding plan） |
| ZHIPU_API_KEY | glm-4.7 | `open.bigmodel.cn/api/paas/v4` | 401 | 身份验证失败（已失效） |
| GLM_API_KEY (cred) | glm-4.7 | `api.z.ai/api/coding/paas/v4` | 401 | token expired（国际版，从未充值） |

## 429 子类型速查

| error.code | message | 根因 | 恢复方式 |
|---|---|---|---|
| 1302 | "您的账户已达到速率限制" | coding plan 并发/RPM 到顶 | 等待冷却（秒级）或提升配额 |
| 1305 | "该模型当前访问量过大" | 模型侧瞬时过载 | 换模型（如 glm-4.7→deepseek）或等几分钟 |
| (无 code) | "service may be temporarily overloaded" | 上游负载 | 重试 + 指数退避 |
| 1113 | "余额不足或无可用资源包" | **误导性** — 实际是 endpoint 错配 | 检查 endpoint 是否 `/coding/paas/v4` |

## 全体连通性诊断脚本

Python，测试所有凭证 × 模型组合。无外部依赖，只用了 standard library。

```python
import json, os, urllib.request, urllib.error

with open(os.path.expanduser("~/.hermes/auth.json")) as f:
    auth = json.load(f)

zai_creds = auth["credential_pool"]["zai"]
models = ["glm-4.7", "glm-5.2", "glm-5-turbo"]
results = []

# Part 1: each auth.json credential
for cred in zai_creds:
    token = cred.get("access_token", "")
    base_url = cred.get("base_url", "")
    label = cred["label"]
    for model in models:
        url = f"{base_url.rstrip('/')}/chat/completions"
        payload = json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": "回复OK"}],
            "max_tokens": 64, "temperature": 0
        }).encode()
        req = urllib.request.Request(url, data=payload,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {token}"})
        try:
            resp = urllib.request.urlopen(req, timeout=15)
            body = json.loads(resp.read())
            content = body.get("choices", [{}])[0].get("message", {}).get("content", "")
            status = "OK" if content else "EMPTY_CONTENT"
        except urllib.error.HTTPError as e:
            err_body = json.loads(e.read())
            msg = err_body.get("error", {}).get("message", "")
            status = f"HTTP {e.code} {msg[:60]}"

# Part 2: env vars against their respective endpoints
for key_name, endpoint in [
    ("ZHIPUAI_API_KEY", "https://open.bigmodel.cn/api/paas/v4"),
    ("ZHIPU_API_KEY", "https://open.bigmodel.cn/api/paas/v4"),
]:
    key_val = os.environ.get(key_name, "")
    if not key_val:
        status = "NOT SET"
        continue
    # ... same pattern as above
```

## ✨ 关键发现：Anthropic 端点绕过 OpenAI 路由限流（2026-06-29 饭后实测）

2026-06-29 下午发现 `/api/coding/paas/v4`（OpenAI 协议）所有模型持续 429 后，尝试了同一 token 走 Anthropic 端点：

```
POST https://open.bigmodel.cn/api/anthropic/v1/messages
x-api-key: <zcode-coding-plan token>
anthropic-version: 2023-06-01
model: GLM-5.2
max_tokens: 64
messages: [{"role": "user", "content": "回复OK"}]
```

**结果**：HTTP 200, 1.3s, content="OK" ✅

这说明 OpenAPI 端点（coding/paas/v4）和 Anthropic 端点（anthropic/v1/messages）在智谱网关上有**不同的限流策略**——前者严格（QPS/并发限制），后者宽松。同一 token、同一 coding plan，只是路由不同。

**这解释了为什么 `glm_review.sh` 几乎总是正常**——它用的是 Anthropic 协议，绕过了 OpenAI 路由的限流。

## 诊断结论解读

- **全 OpenAI 429 + Anthropic OK**：不是 coding plan 问题，是 OpenAI 路由限流。refine 管道会静默 fallback 到 deepseek-v4-flash。`glm_review.sh`（Anthropic）不受影响。

## 影响范围（当所有 GLM 模型不可用时）

| 消费方 | 影响 | 兜底 |
|---|---|---|
| refine 管道 easy/medium | fallback 到 deepseek-v4-flash | ✅ 正常，但 cost/质量不同 |
| 主 profile fallback_model | glm-5-turbo 不可用 | → deepseek-v4-flash（已在主用） |
| compression auxiliary | glm-5.2 不可用 | → 兜底到 deepseek（如配了的话） |
| xunfei.shim | glm-4.7 不可用 | → 无显式兜底，需检查 |