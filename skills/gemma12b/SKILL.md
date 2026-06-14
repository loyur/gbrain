---
name: gemma12b
description: Gemma 4 12B local sidecar — llama.cpp MTP; low-risk read-only probes, classification, log summary
---

# gemma12b — Gemma 4 12B Local Sidecar

## 触发条件

- 需要低风险只读探针（chat-smoke, json-classify, log-summary, simple-exec-candidate）
- 需要本地 12B 模型做快速分类/摘要候选
- daily boundary checks, autoresearch candidate generation

## 运行时

- `runtime`: llama.cpp with MTP speculative decoding
- `server_binary`: /opt/homebrew/bin/llama-server
- `model_path`: ~/.hermes/models/gguf/gemma-4-12b-it/gemma-4-12B-it-Q4_K_M.gguf
- `draft_model_path`: ~/.hermes/models/gguf/gemma-4-12b-it/MTP/gemma-4-12b-it-Q8_0-MTP.gguf
- `endpoint`: http://127.0.0.1:18113/v1
- `context_tokens`: 65536
- MTP drafter: Q8_0, spec_draft_n_max=3

## 用法

### CLI 直接调用

```bash
# Dry-run（不启动服务器）
python3 -m skills.gemma12b.cli --dry-run --text "test"

# Chat smoke test
python3 -m skills.gemma12b.cli --mode chat-smoke --text "你好"

# JSON classification
python3 -m skills.gemma12b.cli --mode json-classify --text "任务描述" --json

# Log summary
python3 -m skills.gemma12b.cli --mode log-summary --file logfile.txt --json

# Simple exec candidate check
python3 -m skills.gemma12b.cli --mode simple-exec-candidate --text "修改config" --json
```

### 通过 localmodel registry（旧路径兼容 shim）

```bash
python3 -m skills.gemma12b.cli --mode chat-smoke --text "test"
```

### Python import

```python
from skills.gemma12b.runtime import _call_chat, maybe_server
with maybe_server(model_info, endpoint=..., keep_server=False, ...):
    result = _call_chat(base_url=..., model=..., mode="generic", ...)
```

## 模式

| mode | 说明 | JSON |
|---|---|---|
| chat-smoke | 健康探针，简短回答 | 否 |
| json-classify | 风险/agent 分类 | 是 |
| log-summary | 日志只读摘要 | 是 |
| simple-exec-candidate | 青蛇执行候选判断 | 是 |
| generic | 通用只读 sidecar | 否 |

## 服务器管理

- 自动启动：如端口 18113 无响应，自动启动 llama-server（--no-auto-start 可关闭）
- 空闲回收：idle_timeout 后自动停止（默认 300s）
- --keep-server：调用后保持服务器运行直到 reaper 回收

## 验证步骤

```bash
# 1. Dry-run 验证 CLI 可用
python3 -m skills.gemma12b.cli --dry-run --text "test"

# 2. 检查模型文件存在
ls -la ~/.hermes/models/gguf/gemma-4-12b-it/gemma-4-12B-it-Q4_K_M.gguf
ls -la ~/.hermes/models/gguf/gemma-4-12b-it/MTP/gemma-4-12b-it-Q8_0-MTP.gguf

# 3. 兼容 shim 验证
python3 -m skills.gemma12b.cli --dry-run --text "test"
```
