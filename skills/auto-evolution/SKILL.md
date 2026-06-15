---
name: auto-evolution
description: Daily Hermes auto-evolution workflow.
---

# Auto Evolution

Every research or optimization run must write one AI wiki experience record.
For multi-round runs, keep one run-level record with per-round summaries.

All wiki, knowledge base, memory, and runtime record files are no-git records.
Only code changes and core Markdown changes enter the outer source git path.

Set `CODEX_REVIEW_PATHS` to allowed source files only.
Set `CODEX_REVIEW_AUTO_COMMIT_PATHS` to the same allowed source files.

Use `scripts/review_gate.sh` for review gate closure.
Do not run `scripts/codex_review_gate.sh` directly.
Do not run `scripts/opencode_review_gate.sh` directly.
Do not create one wiki entry per round.
Do not create a wiki evidence commit.

Cron no-agent dispatchers must preserve child exit codes; do not hide failures
with `|| true` before capturing `$?`.
Every auto-evolution `noAgentScript` path in `cron/jobs.json` must resolve to
an existing shell script or an explicit compatibility wrapper.
