# Cron Consistency Checker — check_hermes_cron_consistency.sh

> Canonical source: `hermes-agent/scripts/check_hermes_cron_consistency.sh` (commit b49fc65)
> Live runtime: `~/.hermes/scripts/check_hermes_cron_consistency.sh`
> Cron schedule: weekly Sun 09:00 Asia/Shanghai (job: hermes-cron-consistency-weekly)

## 5-Class Check (single run)

| Check | Hard fail | Soft warn |
|---|---|---|
| A. Script existence | Missing file → exit 1 | — |
| B. SHA match | Mismatch → exit 1 | — |
| C. bash -n syntax | Syntax error → exit 1 | — |
| D. NOTEBOOKLM_HOME | — | Missing env → exit 0 (warn listed) |
| E. last_status anomaly | — | Anomalous status listed (exit 0) |

Also handles:
- `missing_declared_sha` (warn, not fail) — jobs with empty command_sha256
- `n/a` for non-notebooklm jobs in check D
- `--json` mode for machine-readable output (cron monitoring)

## Exit codes

| Code | Meaning |
|---|---|
| 0 | All hard checks pass (soft warnings ok) |
| 1 | Hard failure (missing file / SHA mismatch / syntax error) |
| 2 | jobs.json not valid JSON |

## Verification commands

```bash
# syntax check
bash -n ~/.hermes/scripts/check_hermes_cron_consistency.sh

# full run (human-readable)
~/.hermes/scripts/check_hermes_cron_consistency.sh

# JSON mode
~/.hermes/scripts/check_hermes_cron_consistency.sh --json

# JSON validity of output
~/.hermes/scripts/check_hermes_cron_consistency.sh --json | python3 -m json.tool > /dev/null
```

## History

- 2026-06-15: Created by qingshe per 朱雀 P1 proposal. First run found 52/53 SHA mismatches (historical drift, cron runner doesn't enforce SHA). Batch sync fixed to 0 mismatches. Weekly cron registered. Committed b49fc65 to hermes-agent.
- SHA is dead metadata in current hermes-agent (scheduler.py doesn't validate command_sha256). The field is reserved for future use. The checker validates it for hygiene, not because cron runner blocks on it.
