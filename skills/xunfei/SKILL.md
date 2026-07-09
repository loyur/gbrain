---
name: xunfei
description: glm-5-turbo 远程模型 — OpenAI 兼容 API（zai coding endpoint）；入口名 xunfei 保留，内部已迁移至 glm-5-turbo
---

# xunfei — glm-5-turbo Remote Model（入口保留，模型已迁移）

> **迁移说明**：本 skill 原为讯飞 Astron Code（astron-code-latest）封装。讯飞 key
> 到期不续费后，已于 2026-06-28 先迁移到 **glm-4.7**，后于 2026-07-04 再次迁移到 **glm-5-turbo**（智谱
> zai coding plan）。入口名 `skills.xunfei` / `skills.xunfei.cli` **保留不变**，因为
> `daily_info_preprocess.py` 等历史调用方依赖该路径；调用语义完全不变，只是底层模型
> 从讯飞先后换成 glm-4.7、glm-5-turbo。

## 触发条件

- 需要调用 glm-5-turbo 远程模型（经 xunfei skill shim）
- WIKI 编译并行 tier 调用（经 rainevo llm_config chain）
- daily_info triage（经 daily_info_preprocess → `python -m skills.xunfei.cli`）
- 需要远程模型生成/分析/摘要

## 凭证

- `api_key_env`: `GLM_API_KEY`（主，从环境变量读取，不在文件中存储明文）
- fallback envs: `ZHIPU_API_KEY`、`ZHIPUAI_API_KEY`

## 当前架构：直连 zai coding plan

> 2026-07-05 起，去掉本地 GLM Router Proxy，所有 GLM 调用直连 zai coding plan 的 OpenAI 协议端点。

所有 GLM 调用直连 `https://open.bigmodel.cn/api/coding/paas/v4`，用 `GLM_API_KEY` 做 Bearer 认证。
429/超时由各调用方自己的 fallback chain 兜底（rainevo `llm_config.py` 三级链 glm-5-turbo→glm-5.2→deepseek；
hermes profile 的 fallback_model 走 deepseek）。

### 直连测试

```bash
curl https://open.bigmodel.cn/api/coding/paas/v4/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $GLM_API_KEY" \
  -d '{"model":"glm-5-turbo","messages":[{"role":"user","content":"回复OK"}],"max_tokens":64}'
```

### 涉及模块

以下模块的 GLM 调用全部直连 zai coding plan 端点：
- `config.yaml` — `providers.zai.api`
- `skills/rainevo/scripts/postcrawl_refine.py` — healthcheck + easy/medium 摘要
- `skills/xunfei/runtime.py` + `cli.py` — 历史调用入口
- `~/.hermes/scripts/zhipu_vl.py` — 视觉调用
- `skills/SupremeFormless/data/crawlers/llm_preprocess.py` — remote backend
- `skills/SupremeFormless/scripts/crawling/run_preprocess_batch.sh` — batch 预处理
- 5 个 crawl cron 脚本 — crawl-01~05

> 历史：2026-06-29 曾引入本地 GLM Router Proxy 做 OpenAI↔Anthropic 协议 fallback，解决早高峰 429。
> 后 429 主因由移时调度覆盖（`llm-peak-avoidance-20260629.md`），proxy 价值下降，于 2026-07-05 移除。

## 用法

### CLI 直接调用

```bash
# Dry-run 测试（不实际请求 API）
python3 -m skills.xunfei.cli --text "你好" --dry-run

# 正常调用
python3 -m skills.xunfei.cli --text "总结以下内容" --file input.txt

# 带 system prompt
python3 -m skills.xunfei.cli --text "分析" --system-prompt "你是分析师"

# 输出到文件
python3 -m skills.xunfei.cli --text "分析" --output /tmp/result.json
```

### Python import

```python
from skills.xunfei.runtime import _call_chat
result = _call_chat(base_url, api_key, model, system, text, max_tokens)
```

## 模型行为

- glm-5-turbo：直接取 `message.content` 作为最终回答
- runtime 对空 content 仍有兜底（取 reasoning_content 末尾），兼容历史 reasoning-first 模型
- 不显式传 thinking 参数（coding endpoint 默认行为）

## 参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| --text | "" | 输入文本 |
| --file | | 输入文件路径 |
| --title | "" | 可选标题前缀 |
| --system-prompt | "" | 系统提示 |
| --input-json | | JSON 文件 {text, content, title, system_prompt} |
| --output | | 写入结果 JSON 文件 |
| --max-tokens | 32768 | 最大 token 数 |
| --timeout | 120 | 请求超时（秒） |
| --temperature | 0 | 温度 |
| --dry-run | | 干跑模式，不请求 API |

## 验证步骤

```bash
# 1. Dry-run 验证 CLI 可用
python3 -m skills.xunfei.cli --text "test" --dry-run

# 2. 检查环境变量（任一即可）
echo $GLM_API_KEY
echo $ZHIPU_API_KEY

# 3. 实际调用冒烟（需网络 + 有效 key）
python3 -m skills.xunfei.cli --text "回复OK" --max-tokens 64
```
