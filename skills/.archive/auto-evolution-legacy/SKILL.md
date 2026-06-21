---
name: auto-evolution-legacy
version: 0.0.0-deprecated
description: |
  DEPRECATED alias for the canonical auto-evolution workflow contract.
  Loading the bare name `auto-evolution` resolves to the canonical skill at
  `skills/local-imports/auto-evolution/SKILL.md`. This stub exists only so the
  legacy `skills/auto-evolution/SKILL.md` path stays valid for `skill_lint.py`
  and historical test references; it is NOT the contract source of truth.
---

# Auto Evolution (legacy alias — see `skills/local-imports/auto-evolution/SKILL.md`)

This file is a legacy stub kept for backwards compatibility with code paths
that reference `skills/auto-evolution/SKILL.md` directly. The canonical
auto-evolution workflow contract — including the daily flow, path
classification, source gate scope, AI wiki record schema, and patch loop —
lives at `~/.hermes/skills/local-imports/auto-evolution/SKILL.md`.

Do not edit this stub to change contract semantics. Update the canonical
skill instead and let this stub continue to mirror only the contract-level
anti-patterns that `scripts/skill_lint.py` checks.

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