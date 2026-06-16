# localmodel/runtime

Runtime modules expose trained local models for explicit, on-demand calls.

## Modules

### `crawler-8b`

- Purpose: crawler/news preprocessing for SupremeFormless.
- Runtime: MLX.
- Production model path: `/Users/loyuruan/.hermes/models/qwen3-8B-mlx-4bit`.
- Adapter: `/Users/loyuruan/.hermes/models/adapters/v11_adapter`.
- Entry: `python3 -m skills.localmodel.cli run crawler-8b --title ... --content ...`.
- oMLX migration: `crawler-8b-omlx` is a canary route only. Prepare it with
  `scripts/localmodel_prepare_crawler8b_omlx.sh fuse`, which creates
  `/Users/loyuruan/.hermes/models/omlx/hermes-crawler-8b-v11-fused`.
  Do not switch production until the fused model passes the same crawler
  preprocess gates as the MLX adapter-backed runtime.

### `xuanwu-qwen36-27b-mtp`

- Purpose: read-only 27B helper for log summaries, commit summaries, simple-exec classification, generic JSON repair, and Wiki/news prechecks.
- Runtime: oMLX OpenAI-compatible server on `http://127.0.0.1:18084/v1`.
- Model path:
  `/Users/loyuruan/.hermes/models/omlx/Qwen3.6-27B-OptiQ-4bit`.
- API model alias: `hermes-smallcode-qwen36-27b-mtp`.
- Hermes read-only route: `localmodel-local/hermes-smallcode-qwen36-27b-mtp`.
- Hermes Wiki use: explicit preflight/simple-draft helper only. It is not in
  Xuanwu's formal cloud compile fallback chain.
- Resource defaults: `65536` context, `4096` helper output tokens, native MTP enabled, one parallel slot, thinking disabled, `900s` idle TTL.
- Entry:
  `python3 -m skills.localmodel.cli run xuanwu-qwen36-27b-mtp --mode log-summary --text ...`.
- Boundary: read-only helper only. Do not route SmallCode or CodeGraph execution through this module; Qingshe uses the same weights only through the `smallcode-local` role route.

### `smallcode-qwen36-27b-mtp`

- Purpose: Qingshe role-route model for low/medium repo-contained execution
  through SmallCode.
- Runtime: llama.cpp OpenAI-compatible server on `http://127.0.0.1:18085/v1`.
- Model path:
  `/Users/loyuruan/.hermes/models/omlx/Qwen3.6-27B-OptiQ-4bit`.
- API model alias: `hermes-smallcode-qwen36-27b-mtp`.
- Hermes role route:
  `qingshe` primary model `smallcode-local/hermes-smallcode-qwen36-27b-mtp`.
- Resource defaults: `65536` context, `8192` max output tokens, native MTP
  enabled, one parallel slot, thinking disabled, `900s` idle TTL.
- Entry:
  `python3 scripts/smallcode_local_exec.py --tier medium --prompt ...`.
- Boundary: do not call this as a general localmodel helper. Qingshe uses it
  only through SmallCode isolation with CodeGraph read-only context; first
  local failure or boundary overflow escalates to Qinglong cloud.

### `smallcode-gemma4-12b-llama`

- Purpose: Qingshe fallback/canary route for low-end simple/simple-code
  execution through SmallCode.
- Runtime: llama.cpp OpenAI-compatible server on `http://127.0.0.1:18113/v1`
  with Gemma 4 12B Q4_K_M target plus Q8_0 MTP drafter.
- Model path:
  `/Users/loyuruan/.hermes/models/gguf/gemma-4-12b-it/gemma-4-12B-it-Q4_K_M.gguf`.
- Draft model path:
  `/Users/loyuruan/.hermes/models/gguf/gemma-4-12b-it/MTP/gemma-4-12b-it-Q8_0-MTP.gguf`.
- API model alias: `gemma-4-12B-it-Q4_K_M.gguf`.
- Hermes role route:
  `qingshe` fallback model `smallcode-llama/gemma-4-12B-it-Q4_K_M.gguf`.
- Resource defaults: `65536` context, `2048` max output tokens, one parallel
  slot, thinking disabled, `300s` idle TTL.
- Entry:
  `python3 scripts/smallcode_local_exec.py --tier <simple|simple-code> --prompt ...`.
- Boundary: Qingshe only uses this route through SmallCode isolated worktrees
  with CodeGraph read-only context. Boundary overflow or first local failure
  escalates to Qinglong.

### `gemma4-12b-sidecar`

- Purpose: low-risk read-only sidecar for daily localmodel boundary probes, log
  triage candidates, simple canary checks, and autoresearch candidate
  generation.
- Runtime: llama.cpp OpenAI-compatible server on `http://127.0.0.1:18113/v1`
  with Gemma 4 12B Q4_K_M target plus Q8_0 MTP drafter.
- Model path:
  `/Users/loyuruan/.hermes/models/gguf/gemma-4-12b-it/gemma-4-12B-it-Q4_K_M.gguf`.
- Draft model path:
  `/Users/loyuruan/.hermes/models/gguf/gemma-4-12b-it/MTP/gemma-4-12b-it-Q8_0-MTP.gguf`.
- API model alias: `gemma-4-12B-it-Q4_K_M.gguf`.
- Resource defaults: `65536` context, `700` max output tokens, one parallel
  slot, thinking disabled, on-demand startup, `300s` idle auto-stop.
- Entry:
  `python3 -m skills.localmodel.cli run gemma4-12b-sidecar --mode log-summary --text ...`.
- Daily probe:
  `python3 scripts/localmodel_gemma12b_daily_probe.py` writes evidence under
  `reports/model-tests/gemma12b-daily-*`.
- Boundary: independent advisory module only. Do not use it as the main
  session model, final router, final review gate, or commit authority. The
  separate `smallcode-gemma4-12b-llama` route is Qingshe fallback only;
  Qingshe's primary writable route is `smallcode-qwen36-27b-mtp`.

### `image-vlm` / `gemma4-e4b-vlm`

- Purpose: local image/OCR understanding for screenshots, crawler images, and
  extracted PDF/video frames.
- Runtime: oMLX OpenAI-compatible server on `http://127.0.0.1:18084/v1`.
- Model path:
  `/Users/loyuruan/.hermes/models/omlx/gemma-4-e4b-it-4bit`.
- API model alias: `hermes-gemma4-e4b`.
- Resource defaults: `32768` context, `2048` backend max output tokens,
  `1800s` idle TTL.
- Entry:
  `python3 -m skills.localmodel.cli run image-vlm --image ... --prompt ...`.
- Boundary: independent localmodel module, not a role primary model. Keep this
  installed while local OCR/image routes exist.

### `omlx-embedding`

- Purpose: local text embeddings for Hermes capability calls and Rainevo
  pattern detection.
- Runtime: oMLX OpenAI-compatible server on `http://127.0.0.1:18084/v1`.
- Model path:
  `/Users/loyuruan/.hermes/models/llama.cpp/hermes-embedding-gte-qwen2-1.5b-1536`.
- API model alias: `hermes-embedding-gte-qwen2-1.5b-1536`.
- Dimension: `1024`.
- Runtime policy: pinned resident in oMLX; do not route through the Ollama
  binary or node-llama-cpp.
- Hermes route:
  `hermes infer embedding create --provider omlx --model llama.cpp/hermes-embedding-gte-qwen2-1.5b-1536 --text ... --json`.
- Boundary: keep Hermes `memorySearch` and `memory-core` disabled; this route
  only exposes an Hermes-compatible embedding capability through the oMLX
  provider.

`xuanwu-qwen36-27b-mtp` is the local Wiki/knowledge preprocessor for Rainevo
summary, classification, and simple-draft routes. Use API model alias
`hermes-smallcode-qwen36-27b-mtp` through the localmodel helper entrypoint.
Do not add it to Xuanwu's formal compile fallback chain.

Do not enable the tested `Qwen3.6-35B-A3B-DFlash` route for production: it
loads DFlash successfully, but repeated structured-output tests produced
invalid JSON.
