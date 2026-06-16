# LLM Configuration

> 更新时间：2026-05-27

## Wiki 编译

由 `skills/rainevo/core/llm_config.py` 统一管理 LLM 调用。

**Provider:** mimo (cloud primary) → unicom-cloud (cloud fallback) → minimax (cloud fallback)
**Model:** `mimo/mimo-v2.5` (主) → `unicom-cloud/DeepSeek-V4-Flash` (云端 fallback) → `minimax/MiniMax-M3` (云端兜底)

本地 27B 只用于显式 preflight/simple draft，不进入玄武正式编译 fallback 链。

**Environment variables:**
- `LLM_MODEL` — 可选 override，默认 `mimo/mimo-v2.5`
- `MIMO_API_KEY` — 可选；默认从 `openclaw.json` 的 `mimo` provider 读取
- `MINIMAX_API_KEY` — MiniMax API key（云端兜底）
- `WIKI_COMPILE_MODEL_CHAIN` / `_WIKI_COMPILE_MODEL_CHAIN` — 可选 override fallback chain

## LLM 调用

```python
from skills.rainevo.core.llm_config import call_llm, call_llm_str

result = call_llm(prompt, system_prompt="...", max_tokens=2048, temperature=0.3)
# → {"ok": True, "content": "...", "retries": N}
```

内建重试：HTTP 5xx/429/timeout/connection → exponential backoff (1s/3s/9s + jitter)，最多3次。
Auth/404/bad-request 等永久错误立即失败。

## Troubleshooting

- **LLM timeout:** 先检查 MiMo 网络/API key，再检查 `UNION`/`MINIMAX_API_KEY` 和网络连接
- **Provider error:** 检查 model 名是否包含 provider 前缀 (e.g. `mimo/model-name`)
