# Model Sourcing & MTP Head Caveats

Reference for procuring or rebuilding the `qwen27b` model (Qwen3.6 27B MTP) or related Qwen3 GGUFs on Apple Silicon.

## MTP Head — why `qwen27b` ≠ `ollama pull qwen3:30b-a3b`

Qwen3 supports **MTP (Multi-Token Prediction)** — an auxiliary head that predicts multiple tokens per step for speculative acceleration. The local `qwen27b` model is built from a GGUF that **preserves the MTP head**.

**Caveat (confirmed 2026-07-06):** the official Ollama registry tag `qwen3:30b-a3b` converts via standard llama.cpp GGUF conversion, which **drops the MTP head**. A naive `ollama pull qwen3:30b-a3b` gives you a functionally similar MoE model but **without** speculative decoding.

| Source | MTP preserved? | Notes |
|---|---|---|
| Local `qwen27b` (custom GGUF) | ✅ Yes | Built from `Qwen3.6-27B-Q4_K_M.gguf` via Modelfile |
| `ollama pull qwen3:30b-a3b` | ❌ No | Standard llama.cpp conversion strips MTP |
| `ollama pull qwen3:32b` | ❌ No | Dense variant, no MTP head to begin with |
| Unsloth GGUF (HF/ModelScope) | ⚠️ Check release notes | Some unsloth quants keep MTP, some don't |

**When MTP matters:** batch Wiki/news summarization, high-throughput prechecks — anywhere memory-bandwidth-bound decode is the bottleneck. For single-shot interactive Q&A the gain is marginal.

## Alternate download sources (when Ollama registry is slow)

### ModelScope (魔搭社区) — China-region fast mirror

Ollama registry speeds from China can be 50-80 MB/s (acceptable) or throttle badly depending on time of day. ModelScope mirrors many GGUF repos with domestic CDN:

| ModelScope repo | What | Quant |
|---|---|---|
| `unsloth/Qwen3-30B-A3B-GGUF` | Unsloth full quant set (mirror) | Q4_K_M … Q8_0 |
| `unsloth/Qwen3-30B-A3B-Thinking-2507-GGUF` | 2507 Thinking variant | multiple |
| `YanfeiSong/Qwen3-30B-A3B-Q4_K_M` | Community Q4_K_M, 25-26 tok/s reported | Q4_K_M |

**Download via modelscope CLI:**
```bash
pip install modelscope
modelscope download --model unsloth/Qwen3-30B-A3B-GGUF \
  Qwen3-30B-A3B-Q4_K_M.gguf --local_dir ~/models
```

Then build Ollama model from the local file via Modelfile (see below).

### Building an Ollama model from a local GGUF (preserves whatever the GGUF contains)

```bash
# 1. Write Modelfile
cat > ~/models/qwen27b.Modelfile <<'EOF'
FROM ~/models/Qwen3.6-27B-Q4_K_M.gguf
TEMPLATE """{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}<|im_start|>user
{{ .Prompt }}<|im_end|>
<|im_start|>assistant
"""
PARAMETER stop "<|im_end|>"
PARAMETER stop "<|im_start|>"
PARAMETER num_ctx 32768
EOF

# 2. Create ollama model
ollama create qwen27b -f ~/models/qwen27b.Modelfile
```

## Quantization cheat sheet (64GB M4 Max, MoE 3B-activated models)

For Qwen3-30B-A3B-class MoE models on 64GB unified memory:

| Quant | Size | Quality loss vs BF16 | When to use |
|---|---|---|---|
| Q4_K_M | ~17GB | ~1-2% | **Default.** Batch summarization, speed-first |
| Q5_K_M | ~20GB | <1% | Quality-sensitive generation (Wiki final drafts) |
| Q6_K | ~23GB | <0.5% | Diminishing returns; only when RAM headroom allows |
| Q8_0 | ~30GB | ~0% | Not worth it — crowds KV cache |
| IQ4_XS / Q3 | ~13GB | 3-5% | Only for extreme memory pressure (not needed at 64GB) |

**KV cache budget at 32k ctx:** ~2.5GB for Qwen3-30B-A3B. At 128k ctx: ~10GB (why we lowered num_ctx to 32768 in 2026-06-24 tuning).

## Wiki-compilation workload notes

When evaluating local models for Chinese Wiki compilation (summarize/extract/structure):

- **MoE 3B-activated (30B-A3B class):** 30-50 tok/s on M4 Max, ideal for batch processing. Speed-tier.
- **Dense 32B (Qwen3-32B / GLM-4-32B-0414):** ~3-5× slower, ~2-5% better quality. Quality-tier — only worth it for final-polish passes.
- **Recommended tiered fallback:** local MoE (speed) → local dense (quality) → remote glm-5.2 (ceiling). Don't replace the MoE; supplement it.

### Field-tested verdict: `ollama pull qwen3:30b-a3b` for Wiki compile (2026-07-06)

**Verdict: NOT suitable for the current Wiki compile pipeline. Two hard blockers.**

Tested on M4 Max / 64GB / Metal 4, model freshly pulled (Q4_K_M, 18GB):

| Blocker | Details |
|---|---|
| **256K ctx KV cache blowup** | ollama's `qwen3:30b-a3b` tag defaults to `num_ctx=262144`. KV cache alone consumed ~52GB → total footprint **70GB** on a 64GB machine → 23% offloaded to CPU → decode **4.9 tok/s** (unusable). Compare: local `qwen27b` (32k ctx) runs 100% GPU at ~112 tok/s. |
| **Base model instruction-following failure** | The `qwen3:30b-a3b` tag ships the **base** weights, not Instruct. Output is self-talk reasoning ("首先用户要求…所以主题可以是…我现在决定…") rather than structured compiled output. Even with explicit "输出：## 主题 + 要点列表" system prompt, the model produced 500+ tokens of deliberation and never reached the formatted answer. |

**Mitigation tested:** limiting `options.num_ctx` to 4096–8192 via `/api/chat` recovered speed to **112 tok/s** and eliminated CPU offload. But instruction-following quality did not improve — this is a base-vs-instruct weight issue, not a config issue.

**Correct path for local Wiki compile (if pursued later):**
1. Use **`Qwen3-30B-A3B-Instruct-2507`** GGUF (available on ModelScope: `unsloth/Qwen3-30B-A3B-Thinking-2507-GGUF`), NOT the base tag.
2. Force `num_ctx ≤ 32768` via Modelfile or `options.num_ctx` — never accept the 256K default on a 64GB machine.
3. Set `think:false` (`/api/chat`) or `reasoning_effort:"none"` (`/v1/chat/completions`) to disable thinking.
4. Compare against the remote `glm-5-turbo→glm-5.2→deepseek` chain — remote is faster to first token and produces cleaner structured output for this task class.

### Local model evaluation checklist (for Wiki/compile suitability)

When pulling a new local model to evaluate for Wiki compilation or any structured-output task, run this diagnostic sequence:

**Step 1 — Memory footprint check (before any inference):**
```bash
ollama ps   # check SIZE and PROCESSOR columns
```
- If SIZE >> model file size (e.g., 18GB model showing 70GB) → KV cache blowup from large `num_ctx`.
- If PROCESSOR shows any CPU% (e.g., `23%/77% CPU/GPU`) → model is partially offloaded to CPU, throughput will collapse 20-50×.
- Fix: set `options.num_ctx` to ≤32768 in the API call, or `PARAMETER num_ctx` in Modelfile.

**Step 2 — Speed test with controlled context:**
```python
payload = {
    "model": "qwen3:30b-a3b",
    "messages": [{"role": "user", "content": "测试"}],
    "stream": False,
    "options": {"num_ctx": 4096, "num_predict": 100}
}
# Use /api/chat (not /v1/chat/completions) to get eval_count and eval_duration
```
- Target: ≥30 tok/s for MoE, ≥10 tok/s for dense on M4 Max.
- `eval_duration` (ns) / `eval_count` = true generation speed excluding load time.

**Step 3 — Content-vs-eval_count diagnostic (thinking model detection):**
- If `eval_count` > 0 but `message.content` is empty or starts with "首先用户要求…" / self-talk → the model is a thinking model outputting reasoning into content, or thinking tokens are consumed but not returned.
- Confirm: add `"think": false` to `/api/chat` payload or `"reasoning_effort": "none"` to `/v1`.
- If content is STILL empty or self-talk after disabling thinking → it's a **base model** (not Instruct), which won't follow formatting instructions. No config fix; need Instruct weights.

**Step 4 — Instruction-following quality check:**
- Use a real compile prompt with explicit output format ("输出：## 主题 + 要点列表").
- If the model produces 500+ tokens of deliberation ("主题可以是…我决定…") without reaching the formatted answer → instruction-following failure. This is a weight-level issue, not fixable via prompting.

**Decision matrix:**

| Speed OK? | Content OK? | Instruction-following OK? | Verdict |
|---|---|---|---|
| ✅ | ✅ | ✅ | Deploy as local compile tier |
| ✅ | ✅ | ❌ | Base model — need Instruct variant |
| ✅ | ❌ | — | Thinking model — disable thinking or use Instruct |
| ❌ | — | — | Context/memory issue — reduce num_ctx or use smaller quant |

### Context-length trap — general rule

**Any Qwen3 MoE model pulled from Ollama defaults to 256K context.** On 64GB unified memory this creates ~52GB of KV cache, forcing CPU offload and collapsing throughput by 20-50×. Always set `num_ctx` explicitly:

```python
# /api/chat — always pass options.num_ctx
payload["options"] = {"num_ctx": 8192, "num_predict": 1200}

# Modelfile — pin at creation time
# PARAMETER num_ctx 32768
```

The local `qwen27b` model avoids this because its Modelfile pins `num_ctx 32768` (since the 2026-06-24 tuning). Any new model pulled via `ollama pull` will inherit the upstream default (256K for Qwen3) unless overridden.
