# Multi-Round Run Boundaries (manual_multi_round N-limit)

## Lesson: 2026-06-19 manual_multi_round 7-round incident

The dispatcher brief for the 2026-06-19 manual_multi_round listed 5 rounds + 7 follow-up items as a single `manual_multi_round` run targeting `scripts/cron/no_agent/auto_evolution_dispatcher.sh Broken pipe / no_change evidence classification`. The 27B agent session was given the entire 7-round brief at once (proc_8585903ae1ce, started 16:43 CST).

The session completed Round 01 of the original 5, then was given the 7-followup run at ~20:30 CST as a single multi-round session. By F2 the session hit the **context-compaction ceiling** at 13 compacted messages, with 6 of 7 follow-up rounds remaining undone. The session was effectively stranded at "F2 in_progress" with all later rounds lost from working memory.

## Rule: cap manual_multi_round at 3-5 rounds per session

Per auto-evolution skill §Run Modes, `manual_multi_round` is "one user-requested target with several sequential landing checkpoints." But each round generates:
- One trace JSON (~2KB) + log
- One review_gate output (GLM + Codex reviews, ~10-30s each)
- One commit message + diff summary
- Pre/post pytest output

Empirically: 5 rounds ≈ 30-45 min of wall clock and ~20-30K tokens of session context (round-1 brief + 4 trace files + 4 review outputs + 4 commit summaries + Round 02-05 brief sections). Going past 5 rounds reliably exhausts the session before completion.

**Recommended cap: 3-5 rounds per manual_multi_round.** Past 5 rounds, split into multiple manual_multi_round sessions OR convert to N independent manual_single runs.

## How to detect you're at the cap

Symptoms:
- `hermes --profile qingshe chat` output shows compaction warnings ("compaction happened at start of F2 round", "13 compacted messages")
- 27B output starts dropping per-round verdicts or claiming rounds it never actually ran
- Trace files for later rounds never materialize

**Recovery**: kill the session, manually create trace stubs for the rounds it claimed to complete, then re-dispatch remaining rounds as fresh `manual_multi_round` or `manual_single` sessions with fresh context.

## Brief template adjustment for multi-round runs

When writing a multi-round brief, include:

```markdown
## Execution rules

1. **Run rounds serially, F1 → F2 → ... → FN**
2. **Each round must produce its own trace file** (trace_F{N}.json + .log)
3. **If session context fills up (compaction warning), STOP after the current round's trace is written and return. Do NOT fabricate later rounds.**
4. **Each round's commit + review_gate must complete before starting the next round**
```

This forces the agent to surface the cap rather than silently losing rounds.

## Reference: dispatch strategy comparison

| Mode | Max rounds | Wall clock | Token cost | Trace granularity |
|---|---|---|---|---|
| `manual_single` | 1 | 10-30 min | low | per-item |
| `manual_multi_round` (recommended) | 3-5 | 30-60 min | medium | per-round |
| `manual_multi_round` (over-cap, anti-pattern) | 5+ | unreliable | high | per-round (often lost) |

**Anti-pattern**: dispatching N≥5 follow-ups as one `manual_multi_round` when they're truly independent targets. Each follow-up usually has its own commit + review_gate + trace, so they should be `manual_single` runs unless they share a tight dependency.

## Incident record

- **Date**: 2026-06-19
- **Session**: proc_8585903ae1ce
- **Outcome**: 1/7 follow-up rounds completed (F1 only); remaining 6 rounds stranded by context exhaustion at F2 in_progress
- **Recovery**: split into 6 independent `manual_single` runs (proc_3a45a832bf23, proc_38ecacf54320, proc_4d6ea26d18ea, proc_571e2dab2796, proc_d0a6a0742d5a, proc_b1c3a9b16c4b) — each completed cleanly in 5-30 min
- **Lesson**: don't trust the brief's "manual_multi_round" mode as license to chain many rounds; treat N≥5 as the threshold to split

## See also

- `references/glm-5.2-heredoc-blindspot.md` — discovered in the same incident
- `references/review-gate-outage-playbook.md` — 5-step recovery playbook also from this incident
- `~/.hermes/reports/agent_artifacts/2026-06-19/trace_01.json` (Round 01 governance exception)
### Preflight 精华（合并自 manual-multi-round-preflight.md，已下线）

#### Trace 命名冲突 Preflight

当天 ~/.hermes/reports/agent_artifacts/<TODAY>/ 已存在 trace_*.json 时（通常是 daily_cron 5:00 已写），manual_multi_round 直接写 trace_01..trace_05 会覆盖数据。标准流程：

```bash
TODAY=$(TZ=Asia/Shanghai date +%Y-%m-%d)
ls -la ~/.hermes/reports/agent_artifacts/${TODAY}/
mkdir -p ~/.hermes/reports/agent_artifacts/${TODAY}/daily_cron_$(TZ=Asia/Shanghai date +%H%M%S)
mv ~/.hermes/reports/agent_artifacts/${TODAY}/trace_*.json ~/.hermes/reports/agent_artifacts/${TODAY}/daily_cron_*/ 2>/dev/null
```

#### Review Gate 健康检查 Preflight

在 manual_multi_round 第一轮前，先确认双 reviewer（GLM + Codex）实际可用：

- GLM: `bash scripts/glm_review.sh --paths tests/empty_test.py 2>&1 | head -5`
- Codex: `env -u CODEX_API_KEY codex doctor` 确认 websocket connected

任一 reviewer 不可用 → 按 review-gate-outage-playbook.md 升级决策，不得让 27B self-decide 跳过。
