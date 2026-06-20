# Dispatcher Marker-Only SIGKILL False Positive

**Date**: 2026-06-20
**Skill**: local-imports:auto-evolution
**Source incident**: E3 dispatcher SIGKILL root-cause research (朱雀, GPT-5.5) → commit 31b3220c (青龙, qinglong)
**Status**: ✅ Resolved

## Summary

`auto_evolution_dispatcher.sh` was triggering manual_single fallback every morning because its fallback path interpreted a 0-byte `.start` marker as SIGKILL evidence. The marker is the **expected output** of `: > "$RUN_MARKER"` (truncate/create empty file) — not failure evidence. Real launches were running successfully for ~29 minutes; fallback was prematurely terminating them.

The misclassification wasted ~30-40 min/day of dispatch + redundant manual_single reruns.

## Root Cause (Evidence)

### What happened

1. `dispatcher.sh` line ~354: `: > "$RUN_MARKER"` creates an empty marker file at run start (intentional — used by R02 "run-scoped freshness" check)
2. dispatcher's parent cron job (`8ab3eccd-36a3-4099-a0b6-f1c702e31039`) recorded `last_status=ok` and `last_run_at=05:29:06` but produced **no trace/wiki/commit**
3. `dispatcher-fallback-manual-delegate.md` playbook said "trigger manual_single if marker exists but no trace within timeout" → triggers manual_single every time

### Diagnostic evidence (proves marker-only is NOT SIGKILL)

| Check | Result | Interpretation |
|---|---|---|
| start marker size | 0 bytes | Expected: `: > "$RUN_MARKER"` is by design 0-byte |
| `log show hermes-cron \| auto_evolution` 04:55-05:15 | empty | No hermes/qingshe SIGKILL events |
| `log show mdworker` 04:55-05:15 | many SIGKILL by mds[121] | macOS Spotlight internal — unrelated |
| Python PID 18035 activity 05:00:12 → 05:29:21 | sustained network activity | **qingshe ran for 29 min**, not dead |
| `kern.memorystatus_vm_pressure_level` | 1 (normal) | Not OOM |

**Classification**: Other / marker-only false positive + observability gap. NOT family A (no hermes SIGKILL), NOT family B (no `Killed: 9`), NOT jettison (mdworker noise unrelated).

### Independent recursive-risk code finding (commit 37c27606)

commit 37c27606 (2026-06-19) added to `BRIEF_PROMPT`:

```bash
source scripts/cron/no_agent/auto_evolution_dispatcher.sh && next_trace_number "$BRIEF_DIR"
```

`dispatcher.sh` has **no `main` guard** — `source` executes the whole main path, not just function definitions. If qingshe obeyed strictly, this would recursively re-launch dispatcher. Not triggered on 2026-06-20 (only one start marker), but deterministic risk for future runs.

## Fix Pattern (commit 31b3220c)

### Change 1: dispatcher-side — STATUS_FILE heartbeat + remove recursive source

Add runtime artifact `${BRIEF_DIR}/${RUN_ID}.status.json` written via `write_status()` helper at these phases:

| Phase | Trigger |
|---|---|
| `marker_created` | After `: > "$RUN_MARKER"` |
| `prewarm_start` / `prewarm_ok` / `prewarm_failed` | Around 27B llama-server prewarm |
| `qingshe_spawned` | After fork of `hermes --profile qingshe chat` |
| `qingshe_wait_done` | After `wait "$qpid"` returns |
| `final_success` / `final_blocked` / `final_no_change` | Before `print_status` |

Update `BRIEF_PROMPT` to:

```
Dispatcher has preallocated TRACE_NUM=${TRACE_NUM}; write trace_${TRACE_NUM}.json and sibling trace_${TRACE_NUM}.log. DO NOT source auto_evolution_dispatcher.sh.
```

(Delete the `source ... && next_trace_number ...` instruction.)

### Change 2: fallback gate — require real evidence

Before triggering manual_single, ALL of these must be false:

- ❌ cron output `Script exited with code -9/137`
- ❌ launchd log has hermes/qingshe/目标 PID `exited due to SIGKILL`
- ❌ status.json phase unchanged past threshold AND qpid dead AND no trace/commit growth

Only then is manual_single fallback justified.

## Verification Recipe

```bash
cd /Users/loyuruan/.hermes

# 1. unsafe source 消除
python3 - <<'PY'
from pathlib import Path
s = Path('scripts/cron/no_agent/auto_evolution_dispatcher.sh').read_text()
assert 'source scripts/cron/no_agent/auto_evolution_dispatcher.sh' not in s
assert 'trace_${TRACE_NUM}.json' in s or 'TRACE_NUM=${TRACE_NUM}' in s
print('PASS unsafe source removed and TRACE_NUM prompt present')
PY

# 2. status write 静态检查
python3 - <<'PY'
from pathlib import Path
s = Path('scripts/cron/no_agent/auto_evolution_dispatcher.sh').read_text()
for needle in ['STATUS_FILE=', 'write_status()', 'marker_created', 'qingshe_spawned', 'qingshe_wait_done']:
    assert needle in s, needle
print('PASS status checkpoints present')
PY

# 3. fallback reference 硬规则
grep -A 3 '禁止 marker-only' skills/local-imports/auto-evolution/references/dispatcher-fallback-manual-delegate.md
```

## Reusable Pattern (for any cron wrapper with marker+timeout fallback)

| ❌ Old pattern | ✅ New pattern |
|---|---|
| Trigger fallback when marker exists + no trace past T seconds | Trigger fallback when status phase stalled past T + qpid dead + no artifact growth |
| No phase writes from wrapper | Wrapper writes status JSON at each lifecycle phase |
| BRIEF_PROMPT asks subagent to `source wrapper.sh && use_func` | Wrapper exports pre-allocated handles (TRACE_NUM etc.); BRIEF_PROMPT says "DO NOT source wrapper.sh" |

## Related

- commit `31b3220c` — `fix(dispatcher): avoid marker-only sigkill false positives`
- 朱雀 wiki: `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/朱雀研究/2026-06-20-E3-dispatcher-sigkill.md`
- related: SKILL.md §Anti-Patterns (marker-only) + §Pitfalls AE-9 (bash source recursive risk)
- related: `devops:hermes-cron-ops` §Pitfall 30+ (marker-only false positive)