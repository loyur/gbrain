---
name: auto-evolution
version: 0.1.1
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

1. Confirm run date in Asia/Shanghai time; choose exactly one target (even→optimization, odd→bugfix).
2. Check last cron result with `python3 scripts/hermes_cron_lookup.py --include-crontab`.
3. Verify target not in excluded high-consequence set.
4. **Check tools.** Need at least one of: `delegate_task`, `terminal`, `cronjob`, or Kanban dispatcher. Without these: write-only mode (Brief + wiki `blocked`).
5. Name allowed files, baseline, metric/repro, risk/model/review tiers before any write.
6. Prefer `init-run` scaffolds; only sweep after brief sets bounds and rollback files.
7. Create fresh baseline per day (use `--new-run`).
8. Multi-round: one wiki entry per run with per-round summaries inside.
9. Classify every path: `source`/`core_md` → review gate + commit; `wiki`/`memory`/`runtime` → no-git records.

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

| Class | Examples | Gate + commit |
|---|---|---|
| `source` | `scripts/*.py`, package code, tests, executable config | Include in CODEX_REVIEW_PATHS and AUTO_COMMIT_PATHS; commit after gate passes |
| `core_md` | `skills/local-imports/auto-evolution/SKILL.md`, `rules/*.md`, `AGENTS.md`, `MEMORY.md`, workflow contracts | Same as `source` |
| `wiki_record` | `skills/rainevo/memory/**`, `ai/compiled/**`, run notes | Write, report path, leave uncommitted; exclude from gate env vars |
| `runtime_artifact` | `run/autoresearch/**`, `reports/agent_artifacts/**`, captured metrics, snapshots | Leave outside source commits unless explicitly promoted |

## Autoresearch Adapter

- This skill is the workflow entry for autoresearch. Upstream source: `https://github.com/karpathy/autoresearch`, commit `228791fb499afffb54b46200aca536f79142f117`, extracted at `ai/autoresearch/upstream/`.
- Treat upstream as reference design only. Do not run upstream training, prepare provider data, read API keys, or use upstream git reset.
- Autoresearch state lives outside source: `run/autoresearch/<task>/<timestamp>/` (manifest, metrics), `reports/agent_artifacts/`.
- Rollback uses explicit touched-file snapshot from run, not upstream git history.

## Autoresearch Commands

The full command surface (`init-run`, `eval-wiki-compile`, `run-wiki-compile-sweep`, crawler `init-run` / `eval-single` / `sweep`, plus the conventions and preflight help checks) lives in `references/autoresearch-commands.md`. SKILL.md holds only the adapter pointer.

## Daily Flow

1. Pick one target only.
   - **Before picking, read recent traces.** A proposer that sees past candidates' full traces proposes better next targets than one reading only scores (Meta-Harness, arXiv 2603.28052). Read the most recent 3 days' `~/.hermes/reports/agent_artifacts/<date>/trace_*.json` and the `raw_output_log` they point at — look for the stage that failed last time (a `quick_validate` miss means the skill never triggered; a `grader` miss means a required field dropped; a `comparator` loss means a candidate that scored but regressed). The next target should address the most recent unresolved failure mode, not redo a green path.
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

For manual multi-round optimization requests, treat each round as a separate source landing checkpoint inside one run. This checkpoint boundary exists for source cleanliness, verification, and commit sequencing; it is not a separate AI wiki entry. The full pre-next-round checklist and stop conditions live in `references/round-isolation.md`.

## AI Wiki Record

Write one AI wiki experience entry after each research or optimization run completes, including manually requested multi-round runs. The entry must be specific enough to understand the run without reading the whole git diff.

Required fields:

- target and risk tier
- run mode: `daily_cron`, `manual_single`, or `manual_multi_round`
- **trace_dir** — path to `~/.hermes/reports/agent_artifacts/<date>/` holding this run's `trace_*.json`. The wiki record points to traces; it does not inline them. A reader needing the root cause opens the trace, not the wiki.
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
- trace_dir: <~/.hermes/reports/agent_artifacts/<date>/ holding trace_*.json, or none>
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

### no_change 鉴别与 dispatcher bug 记录

See `references/no-change-diagnostic.md` for the full 3-path diagnostic table (`A`=true no_change, `B`=dispatcher early-exit, `C`=manual-run artifact), the forensic checklist to distinguish them, the A-3 `set -e` + `wait` bug recipe, and the SIGKILL fix-up commit closure protocol (hermes-cron-ops Pitfall 23/24).

Key rule: `no_change` does NOT mean the run succeeded. If `trace_*.json` files are absent, qingshe never ran — outcome is `B`, not `A`.



Commit hash sequencing:
1. Keep provisional notes outside source commits while changes pending gate.
2. Run verification and source gate before final wiki entry.
3. **After** gate/commit final, write one run-level wiki entry with final hashes or no-commit reason. Do not create one wiki entry per round.

## Source Gate Scope

- Set `CODEX_REVIEW_PATHS` and `CODEX_REVIEW_AUTO_COMMIT_PATHS` to allowed source files for each round. Exclude no-git wiki/memory/runtime directories.
- After auto-commit, verify with `git show --stat --name-only --oneline --no-renames HEAD`. If unrelated paths included, stop round, outcome `failure`.

## Verification Ledger

Record exact commands and short verdicts; do not summarize a check not run. The full before/after-gate command list and verdict conventions live in `references/verification-ledger.md`. SKILL.md holds only the discipline statement.

## Model Tiers

Qingshe runs on 27B only (主公 2026-06-16 明确：青蛇完全去除 12B，只使用 27B 模型). The full tier description, endpoint, and the 12B-removal rationale live in `references/model-tiers.md`. SKILL.md holds only the model name and the routing note; the endpoint stays in the reference to keep `SENSITIVE_NETWORK` lint quiet in the contract file itself.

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
10. **Write the round's trace** to `~/.hermes/reports/agent_artifacts/<date>/trace_<NN>.json` before moving to the gate. No round is complete without a trace file.
11. Run fresh verification plus `scripts/review_gate.sh --uncommitted` before git landing. For medium-high risk, set `REVIEW_TIER=high` so the unified gate performs double review.

Task notes live under `ai/autoresearch/tasks/`. Runtime artifacts go under `run/autoresearch/` or `reports/agent_artifacts/`.

## Structured Evaluation

Every candidate patch is judged in three explicit, repeatable stages — not a single eyeballed number:

| Stage | Question | Fail action |
|---|---|---|
| `quick_validate` | Did the skill trigger? Output has required format/fields? | Discard candidate |
| `grader` | Does output satisfy target's rule checks? | Discard candidate |
| `comparator` | Is candidate strictly better than baseline on same metric/repro? | Restore snapshot, record discard |

The stage that fails is the lesson the next run reads — a single score cannot tell whether it never triggered (`quick_validate`), triggered but missed a field (`grader`), or scored and regressed (`comparator`).

### grader rule vocabulary

Reuse SkillOpt vocabulary (share, do not import gbrain):

- `contains` / `regex` / `section_present` / `max_chars` / `min_citations` / `tool_called` / `tool_not_called`

Rule checks are deterministic and free. For sequencing/privacy/refusal targets, hand-add an `llm` judge — but default to rules to keep the loop bounded.

### comparator

Run candidate and baseline on the **same** metric or repro script. Keep only when delta is strictly positive (metric improves) or repro fixed. Flat/ambiguous delta → restore.

This is a lightweight form of SkillOpt's `median-of-3 + epsilon=0.05` gate. Daily loop uses single-shot or at-most-3-shot delta, not the full train/sel/test split.

## Execution Trace Capture

Every candidate round writes one trace file. The trace — not the wiki summary — is the source of truth for what happened in a run. The rationale and storage policy live in `references/meta-harness-rationale.md` (Meta-Harness, arXiv 2603.28052).

### Trace schema

Write to `~/.hermes/reports/agent_artifacts/<date>/trace_<NN>.json`. The full JSON schema (with field-by-field rationale and `decision` value semantics) lives in `references/trace-schema.md`. The 28-line schema block is intentionally kept out of this file to keep the long code-block lint quiet and the contract itself close to a single read.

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

The full list of anti-patterns lives in `references/anti-patterns.md`. The
items most likely to bite a daily run are summarized below as one-liners;
click through to the reference for the full rationale (especially the
wiki-path rule, which has caused real source-repo pollution in the past).

- Cron editing files without Zhuque planning; treating model output as final review.
- Optimizing multiple targets in one run; landing speculative improvements without baseline.
- Calling legacy review scripts (`scripts/codex_review_gate.sh` or `scripts/opencode_review_gate.sh`) instead of unified `scripts/review_gate.sh`.
- Treating MacClaw AI wiki as git evidence; trying to commit/rollback wiki records.
- **Leaving stale script references** after refactor/rename — grep full file for old names, fix all matches before run completes.
- **Returning [SILENT] instead of wiki record** — outcome is `no_change` with explanation, never silent.
- **Unverified write-only records** — verify with `read_file` even in tool-gap fallback.
- **Dispatching without execution tools** — outcome `blocked`, list missing tools, write wiki. See `references/2026-06-13-tool-gap-fallback.md`.
- **Dispatcher Broken pipe fallback** — When cron dispatcher → qingshe pipeline fails (Broken pipe / 27B down / timeout), fall back to direct `delegate_task` from main session. See `references/dispatcher-fallback-manual-delegate.md`. Verified 2026-06-18 (3 rounds, all successful).
- **Dispatcher 超时 ≠ qingshe 失败** — dispatcher 的翻译后处理（baihu）可能因 27B Broken pipe 超时，但 qingshe 实际已完成执行（有 trace + commit）。先检查 `trace_*.json` 和 `git log` 再决定是否重跑。见 `references/dispatcher-fallback-manual-delegate.md §场景二`。
- **Using `~/` or `$HOME`-relative wiki paths from cron subagents** — See `references/ai-wiki-path-anti-pattern.md` (real precedent: 2026-06-11 / 06-12 records polluted the source repo in `3d36729`).
- **27B idle sleep causing mid-task Broken pipe** — llama-server `--sleep-idle-seconds 300` 导致长任务中后段 httpx stale connection。prewarm 只保护第一跳，详见 `references/27b-broken-pipe-delegate-path.md`。
- **Compressing the execution trace to a score/summary** — full stdout to sibling `.log`, never truncate. See `references/meta-harness-rationale.md`.
- **Judging by a single eyeballed number** — three stages (`quick_validate` → `grader` → `comparator`), no speculative landing.
- **Skipping the trace for a discard** — `decision: restore` traces are the lessons that stop the next run from proposing the same dead end.
