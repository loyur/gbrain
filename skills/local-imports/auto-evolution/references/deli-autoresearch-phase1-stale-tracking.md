# Deli_AutoResearch Phase 1: Stale Tracking + Direction Dedup

## Source

Based on Zhuque evaluation (2026-07-01) of Deli_AutoResearch protocol by Deli Chen (DeepSeek).

**Core gap found**: Hermes in execution-layer (heal_watcher, cron_guard, review_gate) already exceeds Deli, but Hermes is missing **"execution-in-progress self-awareness"** — the ability to detect when a running agent cycle is producing output but zero progress, and the ability to skip repeated attempts at already-verified-invalid directions.

## Phase 1 Implemented Mechanisms

### Mechanism 1: Stale Count Tracking (dispatcher -> baihu prompt injection)

File: `scripts/cron/no_agent/auto_evolution_dispatcher.sh`

**How it works:**
```
1. dispatcher reads ~/.hermes/reports/agent_artifacts/stale_state.json
   - stale_count: N consecutive runs with outcome=no_change
   - stale_since: ISO date when current stale streak started

2. stale_count is injected into BRIEF_PROMPT as a "停滞状态" section

3. After baihu completes:
   - outcome=no_change → stale_count++, stale_since set if first time
   - outcome otherwise → stale_count=0, stale_since="" (reset)

4. Auto-pivot thresholds:
   - stale_count >= 2 → prompt: "⚠️ 已连续N轮无进展，建议自动转向"
   - stale_count >= 4 → prompt: "🚨 已连续N轮无进展，上报人类介入"

5. stale_state.json is persisted (runtime artifact, no git commit)
```

**Runtime file location**: `$HOME/.hermes/reports/agent_artifacts/stale_state.json`
**Schema:**
```json
{
  "stale_count": 3,
  "stale_since": "2026-06-28T05:00:00+08:00",
  "last_update": "2026-07-01T08:37:07+08:00"
}
```

### Mechanism 2: Direction Dedup Query Script

File: `scripts/query_tried_directions.py`

Queries past auto-evolution wiki records (`macwiki/ai/自动进化/*.md`) to check if a candidate direction has already been attempted.

**Usage:**
```bash
# List all targets from last 7 days
python3 ~/.hermes/scripts/query_tried_directions.py --list-all --days 7 --format table

# Search by keyword (check if "rules" direction was already tried)
python3 ~/.hermes/scripts/query_tried_directions.py --keyword "rules" --days 30 --format table

# JSON output for programmatic consumption
python3 ~/.hermes/scripts/query_tried_directions.py --list-all --days 30 --format json
```

**Output fields**: date, mode (daily_cron/manual_single/manual_multi_round), outcome (success/blocked/no_change), target (truncated to 60 chars in table mode)

**Field descriptions:**
- `date`: Run date from wiki filename (YYYY-MM-DD.md)
- `mode`: Run mode as recorded in wiki record
- `outcome`: Final outcome (success / blocked / no_change)
- `target`: First 60 chars of target summary from wiki record

## Design Decisions

1. **Why stale_state.json as runtime artifact (not git)**: The stale state is cross-run, cross-session, cross-machine ephemeral data. Committing it would create git noise on every cron run. It lives under `reports/agent_artifacts/` which is gitignored.

2. **Why prompt injection instead of script-level auto-pivot**: The dispatcher delegates to baihu (28B model). The auto-pivot decision is a semantic one (which direction to try next) that the model can make better than a shell-script heuristic. Prompt injection guides the model without constraining it to a rigid algorithm.

3. **Why 2/4 thresholds**: Deli_AutoResearch's original protocol used 2 rounds of zero progress → auto pivot, 4 rounds → human escalation. These thresholds matched our weekly frequency (daily cron = 7 runs/week → 2 consecutive = 2 days of wasted cycles → auto-pivot is safe; 4 consecutive = half a week wasted → human needed).

4. **Why query_tried_directions.py is a standalone script**: It reads wiki records (git-ignored runtime memory) and outputs structured data for human or model consumption. Keeping it as a standalone Python script (not embedded in the dispatcher) makes it independently useful for any task — not just auto-evolution.

## Future Work (Phase 2+)

See Zhuque evaluation report: `reports/deli_autoresearch_evaluation.md`

- **Phase 2**: unified `work/{task_id}/state/` directory convention
- **Phase 2**: intra-day multi-round dispatcher (subagent self-decides to continue)
- **Phase 3**: file-passing mode for round isolation (read state from files, not conversation context)

## Cross-Reference

- Auto-evolution dispatcher: `scripts/cron/no_agent/auto_evolution_dispatcher.sh` (lines 28-51: stale state helpers; lines 192-213: prompt injection; lines 520-534: stale tracking logic)
- Direction dedup script: `scripts/query_tried_directions.py`
- Original Deli_AutoResearch raw: `macraw/ai/agent-long-running-deli-autoresearch`
- Zhuque evaluation report: `reports/deli_autoresearch_evaluation.md`
- Commit: `52b65ecc`
