---
name: auto-evolution
version: 0.1.0
description: |
  Daily auto-evolution workflow using Zhuque for research,
  autoresearch for bounded experiments, the local 27B model tier,
  and the unified review gate before landing.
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

- Run once per day through cron task `自动进化任务`.
- Main session prepares Brief and summary; does not modify business files.
- Zhuque owns daily research brief: evidence, scope, risk, difficulty, metrics, verification design. Dispatches to the 27B tier for execution (青蛇 runs 27B only since 2026-06-16).
- Excluded: provider/keys/permissions, live trading, destructive cleanup, system crontab, restart, migration.
- Every landing needs fresh verification and unified gate `scripts/review_gate.sh --uncommitted`. Medium-high risk uses `REVIEW_TIER=high`.
- Every research or optimization run must write one AI wiki experience record (success, failure, blocked, or no-change). For multi-round runs, keep one run-level record with a short summary for each round. All wiki, knowledge base, memory, and runtime record files are no-git records — no wiki commit, rollback, or gate handling.
- Only code changes and core Markdown changes enter the outer source git path. Core Markdown includes this skill file, `rules/*.md`, `AGENTS.md`, `MEMORY.md`, and comparable policy files.

## Activation Checklist

Before starting a daily loop:

1. Confirm the run date in Asia/Shanghai time and choose exactly one target.
2. If the schedule or last cron result matters, read it with `python3 scripts/hermes_cron_lookup.py --include-crontab` before consulting logs.
3. Check that the chosen target is not in the excluded high-consequence set from the contract.
4. **Check tool availability.** Must have at least one of: `delegate_task`, `terminal`/bash, `cronjob`, or Kanban dispatcher. Without these, switch to write-only mode: produce Brief, wiki record as `blocked`, skip execution. Do not fabricate dispatch.
5. Name allowed source files, baseline, metric/repro, risk/model/review tiers before any write.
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
| `core_md` | `skills/local-imports/auto-evolution/SKILL.md`, `rules/*.md`, `AGENTS.md`, `MEMORY.md`, workflow contracts | Include in `CODEX_REVIEW_PATHS` and `CODEX_REVIEW_AUTO_COMMIT_PATHS`; commit in the outer source repository after the unified gate passes |
| `wiki_record` | `skills/rainevo/memory/**`, `ai/compiled/**`, generated knowledge pages, run notes, memory indexes | Write the record, report the path, and leave it uncommitted; do not include it in source gate or auto-commit env vars |
| `runtime_artifact` | `run/autoresearch/**`, `reports/agent_artifacts/**`, captured metrics, temporary snapshots | Leave outside source commits unless a separate core workflow explicitly promotes an artifact into source |

## Autoresearch Adapter

- This skill is the workflow entry for autoresearch. Upstream source: `https://github.com/karpathy/autoresearch`, commit `228791fb499afffb54b46200aca536f79142f117`, extracted at `ai/autoresearch/upstream/`.
- Treat upstream as reference design only. Do not run upstream training, prepare provider data, read API keys, or use upstream git reset.
- Autoresearch state lives outside source: `run/autoresearch/<task>/<timestamp>/` (manifest, metrics), `reports/agent_artifacts/`.
- Rollback uses explicit touched-file snapshot from run, not upstream git history.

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
   - **Before picking, read recent traces.** A proposer that sees past candidates' full traces proposes better next targets than one reading only scores (Meta-Harness, arXiv 2603.28052). Read the most recent 3 days' `reports/agent_artifacts/<date>/trace_*.json` and the `raw_output_log` they point at — look for the stage that failed last time (a `quick_validate` miss means the skill never triggered; a `grader` miss means a required field dropped; a `comparator` loss means a candidate that scored but regressed). The next target should address the most recent unresolved failure mode, not redo a green path.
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
7. After run, write daily experience record under `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md` and update `index.md`. These are runtime records, not source commit paths.
8. Wiki record is **mandatory** for every run. If no target found, outcome is `no_change` with explanation. Do not return `[SILENT]`.

## Round Isolation

For manual multi-round optimization requests, treat each round as a separate source landing checkpoint inside one run. This checkpoint boundary exists for source cleanliness, verification, and commit sequencing; it is not a separate AI wiki entry.

Before starting the next round:

1. Confirm the previous round has a captured outcome, verification or gate result, and source commit hash or no-commit reason for the final run record.
2. Confirm target source paths are clean with a path-limited status such as `git status --short -- skills/local-imports/auto-evolution/SKILL.md`.
3. Confirm the AI wiki record paths to update: `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md` and `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/index.md`.
4. Carry forward the previous round's source commit hash when one exists, plus the short summary and any lesson or residual risk for the final run record.

Stop the sequence instead of starting another round if any source diff, failed source gate, required source commit hash, or no-commit reason remains unresolved.

## AI Wiki Record

Write one AI wiki experience entry after each research or optimization run completes, including manually requested multi-round runs. The entry must be specific enough to understand the run without reading the whole git diff.

Required fields:

- target and risk tier
- run mode: `daily_cron`, `manual_single`, or `manual_multi_round`
- **trace_dir** — path to `reports/agent_artifacts/<date>/` holding this run's `trace_*.json`. The wiki record points to traces; it does not inline them. A reader needing the root cause opens the trace, not the wiki.
- per-round summaries for every round attempted in the run
- final outcome: success, failure, blocked, or no_change
- changed source or core Markdown files
- verification commands and results for the run
- unified source review gate command and verdict, when source changed
- source commit hash for each successful landed source or core Markdown change
- no-commit reason for rounds or runs that did not land source
- lessons learned and follow-up risks, or explicit none

Template:

```markdown
- mode: <daily_cron|manual_single|manual_multi_round>
- target: <path or workflow>
- risk_tier: <low|medium-low|medium-high>
- trace_dir: <reports/agent_artifacts/<date>/ holding trace_*.json, or none>
- outcome: <success|failure|blocked|no_change>
- source_changes/commits: <paths + hashes, or none>
- no_commit_reason: <reason or none>
- verification: <command + short verdict per check>
- source_gate: <command + verdict>
- rounds: <per-round summary, result>
- lessons/follow_up_risks: <or none>
```

Outcome: `success` (source landed, gate passed), `failure` (attempted but didn't land), `blocked` (excluded boundary/missing authority), `no_change` (no safe patch found).

For `failure`, `blocked`, and `no_change`, include the exact point where the run stopped, the commands already run, and the next safe action or explicit none.

Record handling:

- `skills/rainevo/memory/MacClaw/` is gitignored runtime memory. Wiki records are no-git experience records — no wiki commit, rollback, or nested gate steps.
- AI wiki records excluded from source gate commit paths.
- Success entries record landed source commit hashes; failure/blocked/no_change entries record reason and residual risk.

Commit hash sequencing:
1. Keep provisional notes outside source commits while changes pending gate.
2. Run verification and source gate before final wiki entry.
3. **After** gate/commit final, write one run-level wiki entry with final hashes or no-commit reason. Do not create one wiki entry per round.

## Source Gate Scope

- Set `CODEX_REVIEW_PATHS` and `CODEX_REVIEW_AUTO_COMMIT_PATHS` to allowed source files for each round. Exclude no-git wiki/memory/runtime directories.
- After auto-commit, verify with `git show --stat --name-only --oneline --no-renames HEAD`. If unrelated paths included, stop round, outcome `failure`.

## Verification Ledger

Record exact commands and short verdicts; do not summarize a check not run.

Before source gate:
1. `python3 scripts/skill_lint.py check skills/auto-evolution --strict`
2. One relevant follow-up check (e.g. `--help`, `git check-ignore -v`, `git status`)
3. `git diff -- <allowed-source-paths>`

After source gate:
1. `git show --stat --name-only --oneline --no-renames HEAD` — confirm only allowed paths committed.
2. `git status --short -- <allowed-source-paths>` — confirm clean.
3. `git -C <wiki-root> log --oneline -1` — no wiki hash advance.
4. `git -C <wiki-root> status --short -- <wiki-paths>` — uncommitted runtime memory.

## Model Tiers

Qingshe runs on 27B only (主公 2026-06-16 明确：青蛇完全去除 12B，只使用 27B 模型):

- 27B (`qwen27b`, endpoint `http://127.0.0.1:18085/v1`): all optimization candidates, log triage, bounded evals, smoke tests, medium-high risk planning, validation design, review prescan, bounded execution. `smallcode_local_exec.py` `simple` / `simple-code` / `medium` tiers all route to 27B now.
- Local model output is advisory until patch loop applies allowlisted diff, reruns baseline, and passes unified gate. High-consequence work excluded from daily loop.

## Patch Loop

1. Name the allowed source files before any write.
2. Snapshot those files or record exact preimage hashes.
3. Run the baseline or repro and append the metric.
4. Use the 27B tier to produce one candidate hypothesis.
5. Apply one small patch only.
6. Rerun the same eval or regression check.
7. **Structured evaluation (see §Structured Evaluation).** Judge the candidate in three stages, not by a single eyeballed number:
   - `quick_validate` — did the skill trigger? does the output carry required format/fields?
   - `grader` — does the output satisfy the target's rule checks (contains/regex/section_present/max_chars/tool_called...)?
   - `comparator` — is the candidate strictly better than the baseline on the same metric/repro?
   - Record which stage decided, and why, in the trace (§Execution Trace Capture). The stage that decided is the lesson the next run reads.
8. Keep the patch only when `comparator` decision is `keep` (metric strictly improves or repro fixed).
9. Restore the snapshot and record discard when any stage fails — write the trace with `decision: restore` and the failing stage's detail. The discard trace is as valuable as the keep trace; do not skip it.
10. **Write the round's trace** to `reports/agent_artifacts/<date>/trace_<NN>.json` before moving to the gate. No round is complete without a trace file.
11. Run fresh verification plus `scripts/review_gate.sh --uncommitted` before git landing. For medium-high risk, set `REVIEW_TIER=high` so the unified gate performs double review.

Task notes live under `ai/autoresearch/tasks/`. Runtime artifacts go under `run/autoresearch/` or `reports/agent_artifacts/`.

## Structured Evaluation

Every candidate patch is judged in three stages before it can land. This replaces the ad-hoc "rerun the same command, eyeball whether the number got better" pattern: the three stages are explicit, repeatable, and leave a record the next run can learn from.

| Stage | Question it answers | Fail action |
|---|---|---|
| `quick_validate` | Did the skill trigger? Does the output carry the required format/fields? | Discard candidate, no patch applied |
| `grader` | Does the output satisfy the target's rule checks? | Discard candidate |
| `comparator` | Is the candidate strictly better than the baseline on the same metric/repro? | Restore snapshot, record discard |

Why three stages and not one score: a single pass/fail number cannot tell the next run *why* a candidate failed — whether it never triggered (`quick_validate`), triggered but missed a required field (`grader`), or triggered and scored well yet regressed versus baseline (`comparator`). The stage that failed is the lesson, and it goes into the trace.

### grader rule vocabulary

Reuse the SkillOpt rule vocabulary so future convergence with gbrain's `skill-optimizer` stays cheap — share the vocabulary, do not import gbrain:

- `contains` — output must include a literal string
- `regex` — output must match a pattern
- `section_present` — a named heading/section must appear
- `max_chars` — output length ceiling
- `min_citations` — minimum source/reference count (for research-shaped targets)
- `tool_called` / `tool_not_called` — a specific tool was / was not invoked

Rule checks are deterministic and free. If the target's quality is about sequencing, privacy, or refusal boundaries, hand-add an `llm` judge during brief construction — but default to rules to keep the daily loop bounded.

### comparator

The comparator runs the candidate and the baseline on the **same** metric or repro script and records the delta. Keep the candidate only when the delta is strictly positive (metric improves) or the repro is fixed. A flat or ambiguous delta restores the snapshot — the daily loop never lands a speculative improvement.

This is a lightweight form of SkillOpt's `median-of-3 + epsilon=0.05` gate. The full SkillOpt gate (with train/sel/test split) lives in gbrain's `skill-optimizer` and stays untouched; the daily loop uses a single-shot or at-most-3-shot delta, not the full split, to keep cost and latency bounded.

## Execution Trace Capture

Every candidate round writes one trace file. The trace — not the wiki summary — is the source of truth for what happened in a run.

This follows Meta-Harness (arXiv 2603.28052): a proposer with full access to past candidates' **source + scores + execution traces** improves far more than one given only scores or summaries. Summaries compress too aggressively and lose the root cause of every failure. In Hermes terms: the wiki record is the index, the trace is the memory the next run reads.

### Trace schema

Write to `reports/agent_artifacts/<date>/trace_<NN>.json`:

```json
{
  "run_date": "2026-06-16",
  "round": "01",
  "mode": "daily_cron",
  "target": "<path or workflow>",
  "risk_tier": "medium-low",
  "model_tier": "27B",
  "baseline": {
    "metric": "<metric name or repro id>",
    "value": 0,
    "command": "<exact baseline command>"
  },
  "candidate": {
    "diff_summary": "<one-line description of the patch>",
    "files": ["<allowed source path>"],
    "preimage_hashes": {"<path>": "<sha>"}
  },
  "evaluation": {
    "quick_validate": {"verdict": "pass", "detail": "<what triggered / what was missing>"},
    "grader": {"verdict": "pass", "checks": [{"op": "contains", "arg": "...", "passed": true}]},
    "comparator": {"baseline_value": 0, "candidate_value": 0, "delta": 0, "decision": "keep"}
  },
  "decision": "keep",
  "commit_hash": "<sha or none>",
  "no_commit_reason": "<reason or none>",
  "raw_output_log": "<sibling .log path holding the candidate's full stdout, or none>"
}
```

### Trace rules

- One trace file per round, one trace_dir per run. The run's wiki record points to the directory, never inlines the traces.
- The candidate's full stdout goes into a sibling `.log` (or `evaluation.detail`), not just the first few lines. Truncating the execution output to a head-only summary is the exact "compression too aggressively" failure Meta-Harness warns against — it throws away the root cause every future run needs.
- Trace files are `runtime_artifact` (no-git). They are the proposer's memory across days, not source evidence.
- Keep traces indefinitely for now; do not auto-clean. Traces are cheap disk, and early deletion breaks the cross-run memory that is the whole point.

## Medium-High Acceptance

Medium-high risk candidates may land only when ALL conditions true:

1. Paths classified as `source` or `core_md` and in allowed list.
2. Named baseline/repro/contract check ran before and after patch.
3. After-patch result strictly better for metric, fixes repro, or tightens contract without expanding authority.
4. Patch reversible from preimage/snapshot without touching wiki, memory, runtime, provider, cron, DB, or permissions.
5. High-tier unified gate passes; landed commit contains only allowed paths.

Discard candidate (outcome `failure`) when verification inconclusive, metric flat, or diff exceeds allowed files. Mark `blocked` when excluded authority required or cannot separate from no-git records.

## Output

- Daily brief: run date, mode, evidence, chosen target, scope, risk tier, model tier, and verification design.
- Execution summary: baseline/repro, patch scope, before/after metrics or fix proof, verification commands, review or double-review result, source commit hash or explicit no-commit reason, AI wiki paths written, and AI wiki entry summary.
- Gate evidence: exact verification command output, `scripts/review_gate.sh --uncommitted` result, and any forced `REVIEW_TIER`.

## Anti-Patterns

- Cron editing files without Zhuque planning; treating model output as final review.
- Optimizing multiple targets in one run; landing speculative improvements without baseline.
- Pulling high-consequence work into daily loop instead of recording as excluded.
- Calling legacy review scripts (`scripts/codex_review_gate.sh` or `scripts/opencode_review_gate.sh`) instead of unified `scripts/review_gate.sh`.
- Treating MacClaw AI wiki as git evidence; trying to commit/rollback wiki records.
- **Leaving stale script references** after refactor/rename — grep full file for old names, fix all matches before run completes.
- **Returning [SILENT] instead of wiki record** — Cron must NEVER skip the wiki record once the auto-evolution task is due or any Brief/wiki record is written. If no target found, outcome is `no_change` with explanation. `[SILENT]` is only valid when no task was due and no record-worthy run occurred; do not let a generic delivery instruction override the skill's mandatory run record.
- **Unverified write-only records** — In tool-gap fallback, still verify with any read-only tools available (for example `read_file`) that the Brief, daily record, and index were written. If readback is unavailable, say so explicitly in both final report and wiki record instead of implying full verification.
- **Dispatching without execution tools** — If `delegate_task`, `terminal`, `cronjob`, and Kanban are all unavailable, set outcome `blocked`, list missing tools, write wiki. See `references/2026-06-13-tool-gap-fallback.md`.
- **Using `~/` or `$HOME`-relative wiki paths from cron subagents** — Wiki records MUST land under the `.hermes` runtime-memory root (gitignored), NOT under the `hermes-agent` source-repo root. The relative form `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md` is interpreted from the **`.hermes` root** (i.e. absolute `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md`). Reading it as relative to `hermes-agent/` puts the file in the source repo, where it is NOT gitignored and will be picked up as a source change (see 2026-06-11 and 2026-06-12 records committed in `3d36729`, violating this skill's own "wiki records are no-git" rule). In report/record content prefer the absolute `~/.hermes/...` form to remove the dual-root ambiguity. If the file-writing tool requires relative paths, anchor them to `~/.hermes`, not the source repo.
- **Compressing the execution trace to a score/summary** — Truncating a candidate's `raw_output_log` to the first few lines, or storing only the final score/outcome in the trace, is the exact failure Meta-Harness (arXiv 2603.28052) warns against. A proposer reading only summaries cannot recover the root cause of past failures and underperforms one with full trace access. Always write the full stdout to the sibling `.log` and keep `evaluation.detail` concrete; the wiki record points to the trace, it does not replace it.
- **Judging a candidate by a single eyeballed number** — "Reran the command, the number looked better" is not evaluation. Every candidate must pass the three stages (quick_validate → grader → comparator); the stage that failed is the lesson the next run reads. A flat or ambiguous delta restores the snapshot — the daily loop never lands a speculative improvement.
- **Skipping the trace for a discard** — A restored/discarded candidate without a trace is a lost lesson. Write `trace_<NN>.json` with `decision: restore` and the failing stage's detail even when the patch was thrown away; the discard traces are what stops the next run from proposing the same dead end.
