# Model Tiers (Full List)

> Reference file extracted from `SKILL.md` §Model Tiers.
> This file holds the full model tier description; SKILL.md holds a short
> pointer.

Qingshe runs on 27B only (主公 2026-06-16 明确：青蛇完全去除 12B，只使用 27B 模型):

- **27B** (`hermes-baihu-qwen36-27b-mtp`, endpoint `http://127.0.0.1:11434/v1`
  via Ollama 0.30.9 Mac App): all optimization candidates, log triage, bounded
  evals, smoke tests, medium-high risk planning, validation design, review
  prescan, bounded execution. `smallcode_local_exec.py` `simple` /
  `simple-code` / `medium` tiers all route to 27B now.
  - **2026-06-24 pivot**: 27B moved from llama-server 18085 (`qwen27b` Q4_K_M)
    to Ollama (`hermes-baihu-qwen36-27b-mtp:131k`). Ollama Mac App runs
    `ollama serve` as a long-lived background process (parent PID 22530, child
    22540); `com.ollama.ollama` is enabled in launchd. Cold-load ~12.6s,
    warm ~1.7s. `extra_body.keep_alive: 5m` keeps the model resident
    (replaces llama-server `--sleep-idle-seconds 300`).
  - **llama-server 18085 plist was retired 2026-06-24**:
    `com.hermes.localmodel.llama-27b.plist` was bootout + `git rm` + archived
    to `~/.hermes/reports/agent_artifacts/2026-06-24/old_llama_plist/`. The
    `prewarm_27b()` function in `auto_evolution_dispatcher.sh` was rewritten
    to ping `11434/api/version` + `11434/v1/chat/completions` (see AE-15).
  - **Dispatcher prewarm is a config pin**: any future local model pivot
    (port / endpoint / model name) must update `prewarm_27b()` in the same
    commit, otherwise the 5:00AM cron BLOCKED on `prewarm_failed` with no
    diff in the wiki (silent failure). See
    `references/ollama-27b-replacement-2026-06-24.md` for the full recipe
    and AE-15 for the pitfall.
- Local model output is advisory until the patch loop applies an allowlisted
  diff, reruns the baseline, and passes the unified gate. High-consequence
  work is excluded from the daily loop.

## Why 27B only (not 12B + 27B)

The 2026-06-16 decision by 主公 removed 12B from the qingshe path entirely:

- 12B was unreliable for medium-high risk planning; 27B is the lowest tier
  that produces diffs the unified gate accepts on first review.
- The dispatcher brief still mentions "27B (autoresearch)" as the canonical
  tier, so 12B had no remaining use case.
- `smallcode_local_exec.py` was updated the same day to route `simple` /
  `simple-code` / `medium` to 27B.

## When to call 27B directly

- The cron dispatcher does not call 27B — it writes a brief and qingshe
  runs as no_agent. If 27B is needed, qingshe issues a `curl` to the
  endpoint above.
- The endpoint is local-only and is the only network address in the
  canonical skill; the `skill_lint` `SENSITIVE_NETWORK` warning is a
  false-positive for this single in-skill use.
- **2026-06-24 迁移注**：旧 endpoint `http://127.0.0.1:18085/v1`（llama-server）
  已被替代。新 endpoint `http://127.0.0.1:11434/v1`（Ollama），
  model `hermes-baihu-qwen36-27b-mtp`。任何脚本 hardcode 18085 都会让
  5:00AM cron prewarm 静默 BLOCKED——见 AE-15 必查项。
