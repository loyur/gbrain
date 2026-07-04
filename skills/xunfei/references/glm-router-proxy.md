# GLM Router Proxy — 架构参考

> 2026-06-29 引入 | commit `12783c05`

## 动机

zai coding plan 的 OpenAI 协议端点（`/api/coding/paas/v4`）持续 429 速率限制，但同一 token 走 Anthropic 协议端点（`/api/anthropic/v1/messages`）正常工作。需要一个透明的本地代理来提供自动 fallback。

## 架构图

```
模块 (OpenAI 协议)
  │ POST /v1/chat/completions
  │ Authorization: Bearer <token>
  ▼
127.0.0.1:8888 (GLM Router Proxy)
  │
  ├── 🟢 首选 → open.bigmodel.cn/api/coding/paas/v4 (OpenAI)
  │               │ POST /chat/completions
  │               │ Authorization: Bearer <token>
  │               │ 超时 25s
  │               │
  │               └── HTTP 429 / 超时 → fallback
  │
  └── 🟡 fallback → open.bigmodel.cn/api/anthropic/v1/messages (Anthropic)
                    │ POST /messages
                    │ x-api-key: <token>
                    │ 超时 25s
```

## 协议映射

### 请求: OpenAI → Anthropic

| OpenAI 字段 | Anthropic 映射 | 说明 |
|---|---|---|
| `Authorization: Bearer` | `x-api-key:` | 认证头重写 |
| `model: "glm-5-turbo"` | `model: "GLM-5-Turbo"` | 模型名映射（glm-5-turbo→GLM-5-Turbo, glm-4.7→GLM-5.2, glm-5.2→GLM-5.2） |
| `messages[0].role/content` | `messages[0].role/content` | 消息体结构一致 |
| `max_tokens` | `max_tokens` | 直接传递 |
| `temperature` | `temperature` | 直接传递 |
| `stream: false` | — | 不支持 streaming |

### 响应: Anthropic → OpenAI

| Anthropic 响应 | OpenAI 响应 | 说明 |
|---|---|---|
| `content[0].text` | `choices[0].message.content` | 内容提取 |
| `model` | `model` | 透传 |
| `usage.input_tokens` | `usage.prompt_tokens` | 重命名 |
| `usage.output_tokens` | `usage.completion_tokens` | 重命名 |
| `stop_reason: "end_turn"` | `finish_reason: "stop"` | 映射 |
| `stop_reason: "max_tokens"` | `finish_reason: "length"` | 映射 |

## Token 来源

从 `~/.hermes/auth.json` 的 `credential_pool.zai` 中找 `label="zcode-coding-plan"` 的条目：
- `access_token` → 用作 Bearer token（OpenAI 端）和 x-api-key（Anthropic 端）
- `base_url` → 用于构造请求 URL
- 每 60s 重新读取一次（支持热更新）

## 迁移检查清单

2026-06-29 `commit 12783c05` 将所有 GLM 调用方迁移到 proxy：

- [x] `config.yaml` — `providers.zai.api` → `http://127.0.0.1:8888/v1`
- [x] `scripts/postcrawl_refine.py` — `_GLM_BASE_URL` → proxy
- [x] `scripts/zhipu_vl.py` — `ZHIPU_URL` → proxy
- [x] `skills/xunfei/runtime.py` — `DEFAULT_BASE_URL` → proxy
- [x] `skills/xunfei/cli.py` — endpoint → proxy
- [x] `skills/SupremeFormless/data/crawlers/llm_preprocess.py` — REMOTE_BASE_URL fallback → proxy
- [x] `skills/SupremeFormless/scripts/crawling/run_preprocess_batch.sh` — 默认 endpoint → proxy
- [x] `scripts/cron/no_agent/crawl-01~05.sh` — 5 个脚本的 `SF_CRAWLER_PREPROCESS_REMOTE_BASE_URL` → proxy
- [ ] `scripts/glm_review.sh` — 已直接用 Anthropic endpoint，不经过 proxy（单独管理）

## 诊断

```bash
# proxy 是否运行
scripts/glm_router.sh status

# 查看最近日志
tail -20 ~/.hermes/logs/glm_router.log

# 模拟 OpenAI 端点故障（暂不可行，需要在 proxy 中阻断）
# 正常测试
curl http://127.0.0.1:8888/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"glm-5-turbo","messages":[{"role":"user","content":"回复OK"}],"max_tokens":64}'

# healthz 检查
curl http://127.0.0.1:8888/healthz
```

## 关键文件

| 文件 | 说明 |
|---|---|
| `scripts/glm_router_proxy.py` (~180 行) | 核心 proxy，Python http.server + urllib，零外部依赖 |
| `scripts/glm_router.sh` | 运维脚本：start/stop/status/restart |
| `~/.hermes/logs/glm_router.log` | proxy 运行日志 |
