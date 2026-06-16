# localmodel/training

Training work for local models lives here.

## Scope

- Dataset builders and repair samples.
- MLX/Ollama/GGUF conversion notes.
- Gate scripts and promotion reports.
- Weekly or manual iteration plans.

## Current Tracks

- `crawler-8b`: production worker, train only `crawler_preprocess`.
- `xuanwu-qwen36-27b-mtp`: read-only 27B helper for summaries, simple routing,
  JSON repair, and Wiki/news prechecks; not a SmallCode or CodeGraph execution route.
- `smallcode-qwen36-27b-mtp`: Qingshe production route through SmallCode and
  the fixed CodeGraph DB for low/medium repo-contained tasks; collect isolated
  diff, MTP, latency, validation failures, and cloud escalation evidence.
- `smallcode-gemma4-12b-llama`: Qingshe fallback route through llama.cpp MTP,
  SmallCode, and the fixed CodeGraph DB for bounded `simple` and `simple-code`
  tiers; collect isolated diff, MTP acceptance, latency, and validation failures
  before any training or runtime decision.
- `qinglong-cloud`: Qinglong MiniMax-M3 cloud route for high difficulty,
  first local failure, boundary overflow, high-consequence, or
  external-side-effect work.
- Retired 14B/35B SmallCode and `xuanwu-35b` tracks are archive-only. Do not
  collect new production iteration evidence for them.

## Active Iteration Plan

- `2026-05-26-qinglong-xuanwu-30b-iteration-plan.md`: observation-first
  plan for current 8B/27B local model iteration. The filename is
  historical; the plan body is the active source.

## Compatibility

The old `skills/model-tuning/` skill has been retired. New task briefs,
training evidence, and runtime entry points should use `skills/localmodel/`.
