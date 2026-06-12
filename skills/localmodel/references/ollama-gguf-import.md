# Ollama GGUF 导入参考

将本地 GGUF 权重文件注册为 Ollama 模型。

## 标准流程

```bash
# 1. 编写 Modelfile（注意：不可用 heredoc 管道给 ollama create，必须用文件）
cat > /tmp/Modelfile << 'MODELFILE'
FROM /absolute/path/to/model.gguf
PARAMETER num_ctx 65536
PARAMETER temperature 0
PARAMETER top_p 0.95
PARAMETER top_k 64
MODELFILE

# 2. 创建模型
ollama create <model-name> -f /tmp/Modelfile

# 3. 验证
ollama list
curl -s http://127.0.0.1:11434/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"<model-name>","messages":[{"role":"user","content":"hi"}],"temperature":0,"max_tokens":20}'
```

## Gemma 4 注意事项

**Gemma 4 必须显式提供 TEMPLATE**，否则 Ollama 会返回空 content（`response=""`、`content=""`）。

### 原因

Gemma 4 GGUF 的 tokenizer 配置中可能不包含 Ollama 能直接推断的 chat template。不加 TEMPLATE 时：
- `/api/generate` 返回 `response: ""`（finish_reason: length）
- `/v1/chat/completions` 返回 `message.content: ""`（finish_reason: length），但 reasoning 字段中有内容

### 修复后的 Modelfile

```bash
cat > /tmp/Modelfile << 'MODELFILE'
FROM /absolute/path/to/gemma-4-12B-it-Q4_K_M.gguf

TEMPLATE """{{ if .Messages }}
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 }}
{{- if eq .Role "user" }}<start_of_turn>user
{{ .Content }}<end_of_turn>
<start_of_turn>model
{{- else if eq .Role "assistant" }}{{ .Content }}{{ if not $last }}<end_of_turn>
{{ end -}}
{{- end }}
{{- end }}
{{- else }}
{{- if .System }}<start_of_turn>system
{{ .System }}<end_of_turn>
{{ end }}{{ .Prompt }}
{{- end }}"""

PARAMETER num_ctx 65536
PARAMETER temperature 0
PARAMETER top_p 0.95
PARAMETER top_k 64
MODELFILE
```

### 验证方法

通过 `/v1/chat/completions` 验证（`/api/generate` 也可能返回空，优先用 chat completions）：

```bash
curl -s --max-time 30 http://127.0.0.1:11434/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"hermes-gemma4-12b-sidecar","messages":[{"role":"user","content":"Say hello in one word."}],"temperature":0,"max_tokens":100}' \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(repr(d['choices'][0]['message']['content']))"
```

期望输出：`'Hello.'`（非空字符串）

Gemma 4 有内置 reasoning 机制，`reasoning` 字段可能包含推理过程，但 `content` 字段必须有实际回复内容才算正常。

## 常见错误

| 错误 | 原因 | 解决 |
|---|---|---|
| `no Modelfile or safetensors files found` | `ollama create` 接受 heredoc 输入的语法不稳定 | 改用 `-f /path/to/Modelfile` 文件方式 |
| `response=""` 或 `content=""` | Gemma 4 缺少 TEMPLATE 指令 | 添加显式 TEMPLATE（见上） |
| `model "xxx" not found, try pulling it first` | 模型未注册或名称拼错 | 先 `ollama list` 确认已注册 |
