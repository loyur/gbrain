# Model Tiers (Full List)

> Reference file extracted from `SKILL.md` §Model Tiers.
> This file holds the full model tier description; SKILL.md holds a short
> pointer.

Qingshe runs on 27B only (主公 2026-06-16 明确：青蛇完全去除 12B，只使用 27B 模型):

- **27B** (`qwen27b`, endpoint `http://127.0.0.1:18085/v1`): all optimization
  candidates, log triage, bounded evals, smoke tests, medium-high risk
  planning, validation design, review prescan, bounded execution.
  `smallcode_local_exec.py` `simple` / `simple-code` / `medium` tiers all
  route to 27B now.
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
