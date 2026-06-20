# Trace Namespace Preflight — 2026-06-19 Incident

## Symptom

A `manual_multi_round` run on 2026-06-19 16:15 CST needed to write
`trace_01.json` … `trace_05.json` into
`~/.hermes/reports/agent_artifacts/2026-06-19/`. The directory
**already contained** two files from the day's 05:00 daily_cron run:

- `trace_01.json` (commit `adc008c8` — fixed dispatcher relative paths)
- `trace_02.json` (commit `01b2822a` — prefixed `reports/agent_artifacts/` paths)

If the manual run had written its own `trace_01.json` over the daily_cron
file, the postmortem chain for the dispatcher-path fixes would have been
silently destroyed, and any wiki record pointing at the daily_cron
`trace_01.json` would have read the wrong trace.

## Fix (preflight)

Before any manual_multi_round or manual_single run:

```bash
DATE=$(TZ=Asia/Shanghai date +%Y-%m-%d)
DIR=~/.hermes/reports/agent_artifacts/$DATE
ARCHIVE="$DIR/daily_cron_$(date +%H%M%S)"
mkdir -p "$ARCHIVE"

# Move any pre-existing trace_*.json and daily-cron briefs/raw logs
for f in "$DIR"/trace_*.json \
         "$DIR"/auto_evolution_${DATE}_*_brief.md \
         "$DIR"/auto_evolution_${DATE}_*_qingshe_raw.log; do
  [ -e "$f" ] && mv "$f" "$ARCHIVE/"
done
```

After the move, the manual run can write `trace_01.json` … `trace_05.json`
without collision.

## Why this is class-level knowledge

- `dispatcher.sh` `BRIEF_DIR` and the qingshe brief instructions both
  hardcode `trace_<NN>.json` naming.
- The cron and the manual run share the same date-stamped artifact dir.
- A future `manual_multi_round` on any date where the cron already ran
  will hit the same collision.

## Reference

- Zhuque brief: `~/.hermes/reports/agent_artifacts/2026-06-19/brief.md`
  §Trace collision preflight
- Resolution trace: `~/.hermes/reports/agent_artifacts/2026-06-19/trace_01.json`
  (Round 01 of the manual run, after the archive move)
- Archived daily_cron traces: `~/.hermes/reports/agent_artifacts/2026-06-19/daily_cron_050028/`