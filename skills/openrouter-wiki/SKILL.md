---
name: openrouter-wiki
description: OpenRouter remote model (Nemotron 3 Super 120B) for wiki compilation preflight and text tasks; free tier, text-only
---

# openrouter-wiki — OpenRouter Remote Model for Wiki

Migrated from `skills/localmodel/runtime/openrouter.py` on 2026-06-14.

## 触发条件

- 需要远程免费模型做 wiki 编译分担
- 需要远程文本摘要/log summary/commit summary
- 讯飞 API 调用量需要分担时

## 运行时

- `runtime`: OpenRouter API
- `alias`: nvidia/nemotron-3-super-120b-a12b:free
- `endpoint`: https://openrouter.ai/api/v1
- `api_key_env`: OPENROUTER_API_KEY
- text-only, no VLM

## 用法

### CLI 直接调用

```bash
# Dry-run（不请求 API）
python3 skills/openrouter-wiki/cli.py --dry-run --text "test"

# Wiki news precheck
python3 skills/openrouter-wiki/cli.py --mode wiki-news --title "标题" --text "正文"

# Wiki simple draft
python3 skills/openrouter-wiki/cli.py --mode wiki-simple-draft --title "标题" --file raw.md

# Log summary
python3 skills/openrouter-wiki/cli.py --mode log-summary --text "日志摘要"

# Commit summary
python3 skills/openrouter-wiki/cli.py --mode commit-summary --text "变更提交上下文"
```

## 凭证

- `api_key_env`: `OPENROUTER_API_KEY`（从环境变量读取）

## 生产路由状态

OpenRouter free-tier models 全部产出英文或触发 rate limits (429)。
当前**不**用于生产 wiki compile 主路。
讯飞 Astron Code 承担 90% 并行 tier (thinking OFF, ~2.6s/job)。
Wiki compile 主路仍为 cloud fallback chain:
`mimo/mimo-v2.5` -> `unicom-cloud/DeepSeek-V4-Flash` -> `minimax/MiniMax-M3`

## 验证步骤

```bash
# 1. Dry-run 验证 CLI 可用
python3 skills/openrouter-wiki/cli.py --dry-run --text "test"

# 2. 检查 API key
echo $OPENROUTER_API_KEY  # 应有值
```
