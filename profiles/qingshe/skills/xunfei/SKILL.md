---
name: xunfei
description: 讯飞 Astron Code 远程模型 — OpenAI 兼容 API；WIKI 编译主力，thinking 默认关闭
---

# xunfei — 讯飞 Astron Code Remote Model

## 触发条件

- 需要调用讯飞 Astron Code 远程模型（astron-code-latest）
- WIKI 编译并行 tier 主力调用
- 需要远程代码模型生成/分析/摘要

## 凭证

- `api_key_env`: `XUNFEI_API_KEY`（从环境变量读取，不在文件中存储明文）
- `endpoint`: `https://maas-coding-api.cn-huabei-1.xf-yun.com/v2`

## 用法

### CLI 直接调用

```bash
# Dry-run 测试（不实际请求 API）
python3 -m skills.xunfei.cli --text "你好" --dry-run

# 正常调用
python3 -m skills.xunfei.cli --text "分析以下代码" --file code.py

# 带 system prompt
python3 -m skills.xunfei.cli --text "总结" --system-prompt "你是技术分析师"

# 输出到文件
python3 -m skills.xunfei.cli --text "分析" --output /tmp/result.json
```

### 通过 localmodel registry（旧路径兼容）

```bash
python3 -m skills.localmodel.cli run xunfei --text "你好" --dry-run
```

### Python import

```python
from skills.xunfei.runtime import _call_chat
result = _call_chat(base_url, api_key, model, system, text, max_tokens)
```

## 模型行为

- astron-code-latest 始终先产生 `reasoning_content`（思考链），再产生 `content`（最终回答）
- thinking 默认 OFF：不显式传 thinking 参数，runtime 直接取 content 字段
- reasoning 仅作诊断输出（reasoning_chars / reasoning_preview）
- 若 content 为空但 reasoning 有值，说明 max_tokens 不足，会用 reasoning 结尾作为 fallback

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

# 2. 检查环境变量
echo $XUNFEI_API_KEY  # 应有值

# 3. 兼容 shim 验证
python3 -m skills.localmodel.cli run xunfei --text "test" --dry-run
```
