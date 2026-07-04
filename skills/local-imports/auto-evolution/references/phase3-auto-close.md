# Phase 3: Auto-Close Implementation (2026-07-04)

Four artifacts completing the auto-evolution closed loop:

## 1. `scripts/register_candidates.py` — 候选池注册

```bash
python3 scripts/register_candidates.py --candidates /tmp/new_candidates.json
python3 scripts/register_candidates.py --candidates -   # stdin
```

Input: `{"source": "...", "candidates": [{"id","target","priority","risk_tier","type","description","estimated_effort"}]}`

Output: writes `~/.hermes/candidates/candidates.json` (deduplicated, priority-sorted) and `~/.hermes/candidates/index.md`.

- Same `id` → update (preserves original `registration_ts`)
- New `id` → append with `registration_ts` timestamp
- Empty input → no-op

## 2. Auto-crystallize in dispatcher

File: `scripts/cron/no_agent/auto_evolution_dispatcher.sh`

Added `auto_crystallize()` helper — called in three final-status branches:

| Branch | Verdict | Crystallize? |
|---|---|---|
| `final_success` | `pass` | ✅ |
| `final_blocked` | `pass-with-note` | ✅ |
| `final_no_change` | `pass-with-note` | ✅ |
| skipped (pool empty) | — | ❌ skipped |

Non-blocking: `2>/dev/null || log "failure ignored"` — crystallize failure never blocks exit 0.

## 3. `scripts/auto_evolution_audit.py` — 每周健康审计

```bash
python3 scripts/auto_evolution_audit.py   # stdout → cron delivery
```

Four audit items:
1. **References** — all files in SKILL.md §References exist on disk
2. **Pitfalls** — all files in pitfalls/index.md table exist
3. **Dispatcher consistency** — 9 pattern checks (BRIEF_PROMPT, run_baihu, parse_output, wiki_write, stale_tracking, pool_check, crystallize, exit_0, no-register-candidates-ref)
4. **Candidate pool** — count, empty days, last replenish date

Output: structured markdown report with emoji health rating.

Registered cron: `0 8 * * 1` (Monday 08:00, —no-agent, deliver=origin)

## 4. `scripts/weekly_chinese_summary.py` — 中文摘要汇总

```bash
python3 scripts/weekly_chinese_summary.py                 # current ISO week
python3 scripts/weekly_chinese_summary.py --week 2026-07-04  # specific week
```

Scans `skills/rainevo/memory/macwiki/ai/自动进化/YYYY-MM-DD.md` for `## 中文摘要` sections, groups by ISO week.

Output: markdown report with per-day summaries and outcome counts.

Registered cron: `0 18 * * 0` (Sunday 18:00, —no-agent, deliver=origin)

## Verification pattern

All scripts are no-git runtime artifacts or source (Pythons). Each smoke-tested before commit:

1. `python3 -c "import ast; ast.parse(...)"` for syntax
2. `bash -n` for shell scripts
3. Integration: run the script against test input, assert output schema
