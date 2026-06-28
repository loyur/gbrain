---
name: xunfei
description: glm-4.7 远程模型 — OpenAI 兼容 API（zai coding endpoint）；入口名 xunfei 保留，内部已迁移至 glm-4.7
---

# xunfei — glm-4.7 Remote Model（入口保留，模型已迁移）

> **迁移说明**：本 skill 原为讯飞 Astron Code（astron-code-latest）封装。讯飞 key
> 到期不续费后，已于 2026-06-28 将内部 endpoint/model 全部迁移到 **glm-4.7**（智谱
> zai coding plan）。入口名 `skills.xunfei` / `skills.xunfei.cli` **保留不变**，因为
> `daily_info_preprocess.py` 等历史调用方依赖该路径；调用语义完全不变，只是底层模型
> 从讯飞换成了 glm-4.7。

## 触发条件

- 需要调用 glm-4.7 远程模型（经 xunfei skill shim）
- WIKI 编译并行 tier 调用（经 rainevo llm_config chain）
- daily_info triage（经 daily_info_preprocess → `python -m skills.xunfei.cli`）
- 需要远程模型生成/分析/摘要

## 凭证

- `api_key_env`: `GLM_API_KEY`（主，从环境变量读取，不在文件中存储明文）
- fallback envs: `ZHIPU_API_KEY`、`ZHIPUAI_API_KEY`
- `endpoint`: `https://open.bigmodel.cn/api/coding/paas/v4`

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

- glm-4.7：直接取 `message.content` 作为最终回答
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
