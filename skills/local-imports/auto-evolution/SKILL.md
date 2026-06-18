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

The full command surface (`init-run`, `eval-wiki-compile`, `run-wiki-compile-sweep`, crawler `init-run` / `eval-single` / `sweep`, plus the conventions and preflight help checks) lives in `references/autoresearch-commands.md`. SKILL.md holds only the adapter pointer.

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

For manual multi-round optimization requests, treat each round as a separate source landing checkpoint inside one run. This checkpoint boundary exists for source cleanliness, verification, and commit sequencing; it is not a separate AI wiki entry. The full pre-next-round checklist and stop conditions live in `references/round-isolation.md`.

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

### no_change 不等于 auto-evolution 实际跑成功 (2026-06-18 dispatcher 实战 pitfall)

`no_change` wiki record **可能由以下 3 种不同路径产生, 真伪必须鉴别**:

| 路径 | 含义 | 鉴别 |
|---|---|---|
| **A. 真正的 no_change** | qingshe 真跑了, 评估了所有候选, 没找到安全目标 | `qingshe_raw.log` 有完整 stdout + `trace_*.json` 文件存在 + `commits=none` + `no_commit_reason: no safe target found` |
| **B. dispatcher 早退 + qingshe 失败** (5:00 SIGKILL / 8:09 Broken pipe) | qingshe 实际**没跑**或 SDK 内部 hang, dispatcher 写 no_change wiki 凑数 | `qingshe_raw.log` 56 字节 "API call failed..." 或 0 字节; `trace_*.json` 文件**不存在**; LLM 服务端 log 时间窗 0 请求 |
| **C. dispatcher 补跑产物** (8:09 manual `cronjob run`) | 手动 run 不算 daily cron, wiki 是补跑产物 | `qingshe_raw.log` 写时间 vs cron 自然触发时间不一致 (pitfall 20: 手动 run 不更新 jobs.json last_run_at) |

**鉴别流程** (大象看到 no_change wiki 必跑):

1. `ls reports/agent_artifacts/<date>/trace_*.json 2>/dev/null` → 有 = 路径 A; 无 = 路径 B
2. `cat reports/agent_artifacts/<date>/qingshe_raw.log` → 完整 stdout = 路径 A; "API call failed" = 路径 B
3. `awk '/^<date>/' ~/.hermes/logs/llama/llama-27b.log` → 时间窗内有 chat 请求 = 路径 A; 0 请求 = 路径 B (LLM 端没触达, 客户端 SDK 病, 详见 `hermes-cron-ops` Pitfall 21)
4. `ls -la ~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/<date>.md` mtime 对比 cron 自然触发时间 → mtime ≈ 自然触发 = 路径 A; mtime ≈ 手动 run 时刻 = 路径 C

**反例信号** (踩坑清单):

- 看到 `no_change` wiki 就报主公 "auto-evolution 今日跑过了, 没事" → 错!可能是路径 B (qingshe 根本没跑)
- `no_change` 算 "今日任务完成" → 错!路径 B 实际是 0 真实产出, 0 评分, 0 候选
- 多次连续 no_change 没追根因 → 错!连续 2 次路径 B = 升级朱雀 (红线 5)

**关联**: `hermes-cron-ops` Pitfall 21 (Broken pipe 误判 LLM 后端) + Pitfall 22 (ps -o etime 误读) + Pitfall 20 (手动 cronjob run 不更新 jobs.json). 三者构成 "dispatcher 跑没跑" 的完整诊断链路.

auto-evolution dispatcher A-3 函数 `set -e` + `wait` 真 bug（2026-06-18 commit 15c998aa 引入，commit 86dd19b9 fix-up）：wait 必须在 set +e 期间，否则子进程任何非零 rc 触发 set -e 立即 exit，QINGSHE_OUTPUT/QINGSHE_EXIT 永不赋值，下游 parse/translate/wiki/raw_log 全部跳过——比修复前更糟。修法：wait 前后加 set +e / set -e 2 行（commit 86dd19b9 +2 -0）。完整 recipe + 4 修法变种见 `references/bash-set-e-wait-bug-2026-06-18.md`（已沉淀到 hermes-cron-ops Pitfall 23）。

auto-evolution dispatcher fix-up commit 收口 SIGKILL 家族（2026-06-18 I-003 fix-up 6 次 SIGKILL 实战）：青龙 SIGKILL 3 次 + 朱雀 1 次 + 青蛇 1 次（27B 未启）+ 白虎 1 次（SIGKILL 前完成 commit 但 message 是 review_gate 默认 'chore: apply reviewed changes' 而非预期 fix-up message）。**SIGKILL 阻断 commit 写入 ≠ 失败**——`git status` M 状态证明 diff 已落，只需 commit 收口。收口路径：白虎（主公授权）> 青蛇（27B 健康时）> 青龙（fallback glm-5.2/deepseek）> 大象违规（最后兜底）。白虎 chat 默认 message 是 `chore: apply reviewed changes`（review_gate 脚本），brief 里要 `git commit -F msg_file` 强制指定 message。详见 hermes-cron-ops Pitfall 24。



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

Every candidate round writes one trace file. The trace — not the wiki summary — is the source of truth for what happened in a run. The rationale and storage policy live in `references/meta-harness-rationale.md` (Meta-Harness, arXiv 2603.28052).

### Trace schema

Write to `reports/agent_artifacts/<date>/trace_<NN>.json`. The full JSON schema (with field-by-field rationale and `decision` value semantics) lives in `references/trace-schema.md`. The 28-line schema block is intentionally kept out of this file to keep the long code-block lint quiet and the contract itself close to a single read.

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
- **Using `~/` or `$HOME`-relative wiki paths from cron subagents** — see `references/ai-wiki-path-anti-pattern.md` (real precedent: 2026-06-11 / 06-12 records polluted the source repo in `3d36729`).
- **Compressing the execution trace to a score/summary** — full stdout to sibling `.log`, never truncate. See `references/meta-harness-rationale.md`.
- **Judging by a single eyeballed number** — three stages (`quick_validate` → `grader` → `comparator`), no speculative landing.
- **Skipping the trace for a discard** — `decision: restore` traces are the lessons that stop the next run from proposing the same dead end.
