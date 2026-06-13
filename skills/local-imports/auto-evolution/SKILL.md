---
name: auto-evolution
version: 0.1.0
description: |
  Daily auto-evolution workflow using Zhuque for research,
  autoresearch for bounded experiments, local 12B/27B model tiers by risk
  level, and the unified review gate before landing.
triggers:
  - "自动进化"
  - "auto evolution"
  - "autoresearch evolution"
  - "每天自动优化"
tools:
  - exec
  - read
  - write
mutating: true
---

# Auto Evolution

## Contract

- Run once per day through the cron task `自动进化任务`.
- Main session only prepares the Recall Brief and summary; it does not modify business files.
- Zhuque (`zhuque`) owns the daily research brief: evidence, scope, risk, difficulty, metrics, and verification design.
- Zhuque directly dispatches the execution lane after the plan:
  - medium-low risk uses the 12B tier for candidate generation and bounded evals.
  - medium-high risk uses the 27B tier for planning, validation design, and bounded execution candidates.
- No provider, key, permission, live trading, destructive cleanup, system crontab, restart, or migration work is allowed from the daily auto-evolution loop.
- Every landing attempt requires fresh verification and the unified gate `scripts/review_gate.sh --uncommitted`.
- Medium-high risk landing must force double review with `REVIEW_TIER=high scripts/review_gate.sh --uncommitted`. This is a review tier only; it does not permit excluded high-consequence work.
- Every research or optimization run must write one AI wiki experience record after the run completes. Success, failure, blocked, and no-change runs are all useful experience. For multi-round runs, keep one run-level record with a short summary for each round.
- All wiki, knowledge base, memory, and runtime record files are no-git records for this workflow, including AI wiki under `skills/rainevo/memory/MacClaw/`. They are experience records, not audit ledgers. Do not use wiki git commit, rollback, or review-gate handling for any wiki record.
- Only code changes and core Markdown changes enter the outer source git path. Core Markdown includes this skill file, `rules/*.md`, `AGENTS.md`, `MEMORY.md`, and comparable policy or contract files that change executable workflow behavior.

## Activation Checklist

Before starting a daily loop:

1. Confirm the run date in Asia/Shanghai time and choose exactly one target.
2. If the schedule or last cron result matters, read it with `python3 scripts/hermes_cron_lookup.py --include-crontab` before consulting logs.
3. Check that the chosen target is not in the excluded high-consequence set from the contract.
4. **Check tool availability.** Before any source write or dispatch plan, enumerate available tools. If `delegate_task`, `terminal`/bash, `cronjob`, or Kanban dispatcher are absent, the session cannot dispatch to qingshe/qinglong — the run must operate in "write-only" mode: produce the Brief, write the wiki record, and record outcome as `blocked` with the missing toolset explicitly listed. Do not fabricate a dispatch or claim execution.
5. Name the allowed source files, baseline command, metric or repro, risk tier, model tier, and review tier before any source write.
6. Prefer `init-run` scaffolds first. Only run sweeps after the brief sets bounds, stop criteria, and rollback files.
7. For a new daily baseline, create a fresh run or pass `--new-run`; do not append metrics to an older task run by accident.
8. For multi-round optimization, reserve one AI wiki experience entry for the completed run, with per-round summaries inside it. The record files are not source commit paths and are not included in the source review gate.
9. Classify every touched path before writing: `source/core md` paths need the outer review gate and source commit; `wiki/knowledge/memory/runtime record` paths are no-git records and must stay out of commit path env vars.

## Run Modes

Choose the run mode before target selection. Do not mix daily cron evidence and manual multi-round evidence into the same decision loop.

| Mode | Scope | AI wiki record |
|---|---|---|
| `daily_cron` | One scheduled daily target chosen from cron evidence, logs, failures, or recurring workflow cost | One daily run-level entry after the run, with the cron context and final outcome |
| `manual_single` | One user-requested target and one landing attempt | One run-level entry after verification or stop, with the source commit hash or no-commit reason |
| `manual_multi_round` | One user-requested target with several sequential landing checkpoints | One run-level entry after the full request completes, with one short summary per round and no per-round wiki entries |

When the mode is `manual_multi_round`, each round may have its own source gate and source commit, but the AI wiki record is still written once at the end of the run.

## Path Classification

Classify paths before source writes and before running the gate. If the classification is unclear, stop and record `blocked` instead of guessing.

| Class | Examples | Gate and commit handling |
|---|---|---|
| `source` | `scripts/*.py`, package code, tests, config that controls executable behavior | Include in `CODEX_REVIEW_PATHS` and `CODEX_REVIEW_AUTO_COMMIT_PATHS`; commit in the outer source repository after the unified gate passes |
| `core_md` | `skills/auto-evolution/SKILL.md`, `rules/*.md`, `AGENTS.md`, `MEMORY.md`, workflow contracts | Include in `CODEX_REVIEW_PATHS` and `CODEX_REVIEW_AUTO_COMMIT_PATHS`; commit in the outer source repository after the unified gate passes |
| `wiki_record` | `skills/rainevo/memory/**`, `ai/compiled/**`, generated knowledge pages, run notes, memory indexes | Write the record, report the path, and leave it uncommitted; do not include it in source gate or auto-commit env vars |
| `runtime_artifact` | `run/autoresearch/**`, `reports/agent_artifacts/**`, captured metrics, temporary snapshots | Leave outside source commits unless a separate core workflow explicitly promotes an artifact into source |

## Autoresearch Adapter

- This skill is the workflow entry for autoresearch. `ai/autoresearch/README.hermes.md` is retained as provenance and background reference.
- If older autoresearch notes mention legacy review scripts, treat those lines as stale background; this skill's unified gate rule is authoritative for landing.
- Upstream source: `https://github.com/karpathy/autoresearch`, commit `228791fb499afffb54b46200aca536f79142f117`, extracted at `ai/autoresearch/upstream/`.
- Treat upstream as a reference design only. Do not run upstream training, prepare provider data, read API keys, or use upstream git reset mechanics for state.
- Autoresearch state lives outside source:
  - manifest: `run/autoresearch/<task>/<timestamp>/manifest.json`
  - metrics: `run/autoresearch/<task>/<timestamp>/metrics.jsonl`
  - captured stdout/stderr and relocated state artifacts under the same run directory
  - reports under `reports/agent_artifacts/`
- Rollback uses the explicit touched-file snapshot from the run, not upstream git history.

## Autoresearch Commands

- Create a scaffold only:
  `python3 scripts/autoresearch_hermes.py init-run --task <slug>`
- Wiki compile plan eval:
  `python3 scripts/autoresearch_hermes.py eval-wiki-compile --domain finance --limit 20 --task wiki-compile-plan`
- Wiki compile bounded sweep:
  `python3 scripts/autoresearch_hermes.py run-wiki-compile-sweep --domain finance --task wiki-compile-plan`
- Crawler preprocessing eval scaffold:
  `python3 scripts/autoresearch_crawler_eval.py init-run --task <slug>`
- Crawler preprocessing single eval or sweep:
  `python3 scripts/autoresearch_crawler_eval.py eval-single ...`
  `python3 scripts/autoresearch_crawler_eval.py sweep ...`

Use command help for parameter details. Keep evals bounded, repeatable, and dry-run unless the daily brief explicitly authorizes a small source patch.
`eval-wiki-compile`, crawler `eval-single`, and crawler `sweep` reuse or append to an existing task run unless `--new-run` is set, so record the intended run directory before comparing metrics.

Preflight help checks:

- `python3 scripts/autoresearch_hermes.py --help`
- `python3 scripts/autoresearch_crawler_eval.py --help`

## Daily Flow

1. Pick one target only.
2. On even Asia/Shanghai dates, choose an optimization target from frequent or high-cost daily workflows.
3. On odd Asia/Shanghai dates, choose a bugfix target from failures, review findings, cron errors, or repeated manual corrections.
4. **Confirm execution tools are available.** At minimum one of: `delegate_task`, `terminal`/bash, `cronjob`, or Kanban dispatcher. If none of these tools exist in the current session, switch to **write-only mode**: produce the Brief, write the wiki record as `blocked`, and skip all execution steps (5–7). Do not guess at a fix or fabricate a dispatch.
5. Build a measurable baseline or reproduction before patching.
6. Run one small candidate loop at a time:
   - snapshot allowed files
   - baseline or repro
   - candidate patch
   - bounded eval or regression check
   - keep only if metrics improve or the repro is fixed
   - otherwise restore and record discard
7. After the run completes, write the daily experience record under `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md` (relative path from hermes-agent root — never use `~/` or `$HOME`) and update that directory's `index.md`. These files are runtime records, not a second optimization target, not source commit paths, and not MacClaw git evidence.
8. The daily wiki record is **mandatory** for every run regardless of outcome. If the run finds no suitable target, the outcome is `no_change` and the record must explain why no target was chosen. Do **not** return `[SILENT]` in place of a wiki write.

## Round Isolation

For manual multi-round optimization requests, treat each round as a separate source landing checkpoint inside one run. This checkpoint boundary exists for source cleanliness, verification, and commit sequencing; it is not a separate AI wiki entry.

Before starting the next round:

1. Confirm the previous round has a captured outcome, verification or gate result, and source commit hash or no-commit reason for the final run record.
2. Confirm target source paths are clean with a path-limited status such as `git status --short -- skills/auto-evolution/SKILL.md`.
3. Confirm the AI wiki record paths to update: `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md` and `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/index.md`.
4. Carry forward the previous round's source commit hash when one exists, plus the short summary and any lesson or residual risk for the final run record.

Stop the sequence instead of starting another round if any source diff, failed source gate, required source commit hash, or no-commit reason remains unresolved.

## AI Wiki Record

Write one AI wiki experience entry after each research or optimization run completes, including manually requested multi-round runs. The entry must be specific enough to understand the run without reading the whole git diff.

Required fields:

- target and risk tier
- run mode: `daily_cron`, `manual_single`, or `manual_multi_round`
- per-round summaries for every round attempted in the run
- final outcome: success, failure, blocked, or no_change
- changed source or core Markdown files
- verification commands and results for the run
- unified source review gate command and verdict, when source changed
- source commit hash for each successful landed source or core Markdown change
- no-commit reason for rounds or runs that did not land source
- lessons learned and follow-up risks, or explicit none

Use this template for each run-level entry:

```markdown
## Run YYYY-MM-DD HH:MM: <short title>

- mode: <daily_cron|manual_single|manual_multi_round>
- target: <path or workflow>
- risk_tier: <low|medium-low|medium-high>
- outcome: <success|failure|blocked|no_change>
- source_changes: <paths or none>
- source_commits: <hashes or none>
- no_commit_reason: <reason or none>
- verification:
  - `<command>`: <short verdict>
- source_gate: <command and verdict, or not run because no source changed>
- rounds:
  - <round number or single>: <summary, verification result, commit or stop reason>
- lessons: <what should be remembered next time>
- follow_up_risks: <risks or none>
```

If a run produces no landed change or the gate fails, write a failure, blocked, or no_change entry. Include the no-commit reason, verification evidence, and residual risk.

Outcome taxonomy:

- `success`: the run landed at least one source or core Markdown change, verification passed, the unified source gate passed, and an outer source commit landed.
- `failure`: a candidate source change was attempted but did not land because verification failed, the gate failed, or the change was discarded after evaluation.
- `blocked`: the proposed optimization crossed an excluded boundary, required missing authority, depended on unavailable evidence, or could not be safely scoped to allowed source files.
- `no_change`: analysis found no safe or useful patch. Record the evidence checked and why no source diff was created; do not report it as an optimization success.

For `failure`, `blocked`, and `no_change`, include the exact point where the run stopped, the commands already run, and the next safe action or explicit none.

Record handling:

- `skills/rainevo/memory/MacClaw/` is gitignored runtime memory for this workflow. All wiki records are no-git experience records. Do not run wiki git commit, wiki rollback, or nested wiki review gate steps.
- AI wiki records are not included in source gate commit paths. The source review gate only covers source diffs that are intended to land in the outer repository.
- Record landed source commit hashes in a success entry. For failure, blocked, or no_change entries, record the reason, verification, and remaining risk instead.
- The final user-facing summary must list the AI wiki paths written and a short summary of each entry.

Commit hash sequencing:

1. During the run, keep provisional notes outside source commits if source changes are still pending gate or commit.
2. Run verification and the source gate for source or core Markdown changes before writing the final AI wiki experience entry.
3. After source gate and commit state are final, write one run-level wiki entry with the final source commit hashes or no-commit reasons.
4. Do not create one wiki entry per round only to track hashes; keep one entry per completed research or optimization run.

## Source Gate Scope

For each landed round, make the source gate path scope explicit instead of relying on repository-wide defaults.

- Set `CODEX_REVIEW_PATHS` to the allowed source files for that round.
- Set `CODEX_REVIEW_AUTO_COMMIT_PATHS` to the same allowed source files when auto-commit is enabled.
- Do not include `skills/rainevo/memory/MacClaw/` or generated run artifacts in either variable.
- After auto-commit, verify the landed commit with `git show --stat --name-only --oneline --no-renames HEAD` and record whether only allowed source paths were committed.
- If the gate attempts to include unrelated paths, stop the round, leave the AI wiki entry as `failure`, and record the path-scope mismatch.

## Verification Ledger

Each round needs a small, reproducible ledger in the AI wiki record. Record exact commands and short verdicts; do not summarize a check that was not run.

Before the source gate:

1. `python3 scripts/skill_lint.py check skills/auto-evolution --strict` for this skill.
2. One relevant command for the changed rule, such as an autoresearch `--help`, `git check-ignore -v`, or path-limited `git status`.
3. `git diff -- <allowed-source-paths>` to confirm the source diff matches the intended patch.

After the source gate:

1. `git show --stat --name-only --oneline --no-renames HEAD` to confirm the outer source commit contains only allowed source or core Markdown paths.
2. `git status --short -- <allowed-source-paths>` to confirm source paths are clean.
3. `git -C <wiki-root> log --oneline -1` only as a no-change sentinel; the hash must not advance due to the AI wiki record.
4. `git -C <wiki-root> status --short -- <wiki-record-paths>` to show the no-git record paths remain uncommitted runtime memory.

## Model Tiers

- 12B tier: use `gemma4-12b-sidecar` with autoresearch for medium-low risk optimization candidates, log triage, repeated workflow clustering, bounded evals, and smoke evidence.
- 27B tier: use `xuanwu-qwen36-27b-mtp` with autoresearch for medium-high risk planning, validation design, review prescan, larger-context synthesis, and bounded execution candidates; use `smallcode-qwen36-27b-mtp` only through `scripts/smallcode_local_exec.py`.
- Local model output is advisory until the patch loop applies an allowlisted diff, reruns the baseline, and passes the unified gate. Do not let `gemma4-12b-sidecar` or `xuanwu-qwen36-27b-mtp` write directly to source files or act as commit authority.
- High-consequence work is recorded as excluded from the daily loop rather than escalated to another role; the daily run must choose a target that remains within the medium-low or medium-high risk range.

## Patch Loop

1. Name the allowed source files before any write.
2. Snapshot those files or record exact preimage hashes.
3. Run the baseline or repro and append the metric.
4. Use the selected 12B or 27B tier to produce one candidate hypothesis.
5. Apply one small patch only.
6. Rerun the same eval or regression check.
7. Keep the patch only when metrics improve or the repro is fixed.
8. Restore the snapshot and record discard when the candidate fails.
9. Run fresh verification plus `scripts/review_gate.sh --uncommitted` before git landing. For medium-high risk, set `REVIEW_TIER=high` so the unified gate performs double review.

Task notes live under `ai/autoresearch/tasks/`. Runtime artifacts go under `run/autoresearch/` or `reports/agent_artifacts/`.

## Medium-High Acceptance

Medium-high risk candidates may land only when all acceptance conditions are true:

1. The changed paths are already classified as `source` or `core_md` and are in the round's allowed source list.
2. The candidate has a named baseline, repro, or contract check that ran before and after the patch.
3. The after-patch result is strictly better for the chosen metric, fixes the named repro, or tightens the documented workflow contract without expanding execution authority.
4. The patch is reversible from the recorded preimage or snapshot without touching wiki, memory, runtime artifacts, provider settings, cron, database state, or permissions.
5. The high-tier unified gate passes and the landed commit contains only the allowed source or core Markdown paths.

Discard the candidate and update the AI wiki entry as `failure` when verification is inconclusive, the metric is flat, or the diff expands beyond the allowed files. Mark the round `blocked` when the candidate requires excluded high-consequence authority or cannot be separated from no-git wiki/runtime records.

## Output

- Daily brief: run date, mode, evidence, chosen target, scope, risk tier, model tier, and verification design.
- Execution summary: baseline/repro, patch scope, before/after metrics or fix proof, verification commands, review or double-review result, source commit hash or explicit no-commit reason, AI wiki paths written, and AI wiki entry summary.
- Gate evidence: exact verification command output, `scripts/review_gate.sh --uncommitted` result, and any forced `REVIEW_TIER`.

## Anti-Patterns

- Letting cron directly edit files without Zhuque planning.
- Treating 12B or 27B output as final review.
- Optimizing multiple targets in one daily run.
- Landing a speculative improvement without a measurable baseline.
- Pulling high-consequence work into the daily loop instead of recording it as excluded.
- Calling `scripts/codex_review_gate.sh` or `scripts/opencode_review_gate.sh` directly instead of the unified `scripts/review_gate.sh`.
- Treating MacClaw AI wiki records as a git evidence repository or trying to commit/rollback them with nested git.
- **Leaving stale script/command references in this skill after a refactor or rename.** After renaming or removing a script referenced anywhere in this SKILL.md (autoresearch commands, preflight checks, verification ledger), grep the full file for the old name and fix every match before the run is considered complete. Falling back on "the cleanup caught the prose but missed the code blocks" is the pattern — one grep passes both.
- **Returning [SILENT] instead of writing a wiki record.** The cron agent must NEVER return `[SILENT]` when a wiki record is expected. If no suitable optimization/fix target is found on a given day, the outcome is `no_change` and a wiki record explaining why must still be written. `[SILENT]` is only valid when there is genuinely nothing to report (no task was due); it must never suppress an obligated wiki write. The cron prompt should contain an explicit enforcement block stating this.
- **Trying to dispatch when execution tools are absent.** If `delegate_task`, `terminal`/bash, `cronjob`, and Kanban dispatcher are all unavailable, do not fabricate a dispatch, pretend to execute, or claim "qingshe has been dispatched." Write the Brief, set outcome to `blocked` with the missing toolset explicitly listed, and proceed to the wiki record. See `references/2026-06-13-tool-gap-fallback.md` for a worked example.
- **Using `~/` or `$HOME`-relative paths for wiki writes from cron-spawned subagents.** When the cron agent delegates to a subagent (e.g. via `delegate_task`), the subagent's working directory may differ from the parent's. Wiki record paths must use relative paths from the hermes-agent root (e.g. `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md`), not `~/skills/...` or other `$HOME`-dependent forms. The cron prompt should specify the relative path explicitly.
