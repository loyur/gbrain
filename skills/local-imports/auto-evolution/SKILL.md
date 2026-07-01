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
5. **Stale count preflight.** Read `~/.hermes/reports/agent_artifacts/stale_state.json`. If `stale_count >= 2` the next brief should enforce an auto-pivot (different target class entirely); if `stale_count >= 4` flag human intervention in the wiki record.
5b. **Direction dedup.** If the target candidate matches a past attempt (check via `python3 ~/.hermes/scripts/query_tried_directions.py --keyword <target-keyword> --days 30`), skip it and pick a fresh direction.
6. Codex OAuth health: `bash scripts/cron/no_agent/codex_health_check.sh`
6. **Hermes binary stability**: 在派长 subagent (`hermes --profile X chat -q ...`) 前快照 `hermes --version`。**任何 in-flight subagent 期间若 hermes 二进制被替换（brew upgrade / hermes update / 系统更新触发重启），subagent 会被 SIGKILL**。若主公已知即将升级，要么 (a) 等 subagent 完成，要么 (b) 用 snapshot 二进制派工，要么 (c) 接受 subagent 中断 + 重派。检测：`pgrep -fl "hermes.*chat.*--yolo" | grep -v grep` 列当前 in-flight subagent；如有 + 主公宣布升级 → 主动告诉主公 subagent 会被 kill。
6. Name allowed files, baseline, metric/repro, risk/model/review tiers before any write.
7. Prefer `init-run` scaffolds; only sweep after brief sets bounds and rollback files.
8. Create fresh baseline per day (use `--new-run`).
9. Multi-round: one wiki entry per run with per-round summaries inside.
10. Classify every path: `source`/`core_md` → review gate + commit; `wiki`/`memory`/`runtime` → no-git records.
9a. **Preflight before round 1 of `manual_multi_round`** (see `references/manual-multi-round-preflight.md`):
    - archive same-day `trace_*.json` from prior `daily_cron` runs into `daily_cron_HHMMSS/` subdir
    - dry-run `scripts/review_gate.sh` on clean state to confirm GLM + Codex reviewers are 200 OK
    - if either reviewer is unavailable, escalate to Zhuque (see §3 of that reference) before round 1 starts; **never let 27B self-decide** to bypass a failing gate.
9b. **Preflight 每轮假设检查**: `bash ~/.hermes/scripts/preflight_per_round_check.sh --brief <brief-file>`
    - 在每个 brief 写入后、派工前执行
    - 确认 brief 包含「本轮假设」和「本轮不碰」字段
    - FAIL 时不得跳过派工

## Run Modes

Choose the run mode before target selection. Do not mix daily cron evidence and manual multi-round evidence into the same decision loop.

| Mode | Scope | AI wiki record |
|---|---|---|
| `daily_cron` | One scheduled daily target chosen from cron evidence, logs, failures, or recurring workflow cost | One daily run-level entry after the run, with the cron context and final outcome |
| `manual_single` | One user-requested target and one landing attempt | One run-level entry after verification or stop, with the source commit hash or no-commit reason |
| `manual_multi_round` | One user-requested target with several sequential landing checkpoints | One run-level entry after the full request completes, with one short summary per round and no per-round wiki entries |

When the mode is `manual_multi_round`, each round may have its own source gate and source commit, but the AI wiki record is still written once at the end of the run.

> **Cross-ref (2026-06-20)**: 大象派工前的 brief-level guard 见 `skills/devops/hermes-routing-brain/SKILL.md` §Brief Guard — 检测 brief N≥5 项/轮并建议拆成 N 个 manual_single 串行，避免本节 §Dispatch strategy 所述 27B context compaction 中断。执行侧三件套（brief guard + idempotency + 27B scope check）见 `references/manual-single-preflight.md` 与 `references/dispatch-strategy.md`。

### manual_single idempotency guard (prevent duplicate commit on re-dispatch)

When the same `manual_single` brief is re-dispatched to the 27B tier (a cron retry, a dispatcher timeout that actually succeeded, or a human re-trigger), the 27B has no built-in memory that it already landed the change. Without a guard it re-applies the same patch and produces a **duplicate commit**. This guard runs **after the brief is received but BEFORE fresh verification / the Patch Loop** — it is the earliest check, because its whole point is to avoid redoing finished work.

**Check (pseudocode):**

```bash
# After brief received, before any write:
if [[ -n "${brief_expected_commit_hash:-}" ]]; then
  last=$(git log --oneline -1 -- <allowed_files>)
  if [[ "$last" == *"$brief_expected_commit_hash"* ]]; then
    echo "already done at $brief_expected_commit_hash, skip re-dispatch"
    exit 0   # outcome=no_change, reason="already landed at <hash>"
  fi
fi
```

**Rules:**
- The guard keys on `brief.expected_commit_hash` (the hash the brief expects to produce or match) scoped to the brief's `allowed_files`. If the last commit touching `allowed_files` already carries that hash, the work is already landed — do NOT re-dispatch, report `already done at <hash>`, and exit 0.
- If the brief carries no `expected_commit_hash`, the guard is a no-op (first run, or brief author omitted the field). Log `no expected_commit_hash in brief, idempotency guard skipped` in the trace and proceed normally.
- `exit 0` here means outcome `no_change` with reason `already landed at <hash>` — NOT `success`. Write the wiki entry accordingly so the run is auditable as `guard fired, no duplicate work`.
- Scope the `git log` to `allowed_files` only (not the whole repo), so an unrelated later commit on another path does not falsely satisfy the guard.
- This guard complements (does not replace) the §Patch Loop step 0 MANDATORY preflight and the fresh verification in step 11. It fires earliest — before any write.

**Why `git log -- <allowed_files>` and not `git status`:** per Anti-Pattern / Pitfall AE-5, the working tree routinely carries pre-existing M files from other sessions (e.g. hermes update residue). `git status` reflects that noise; `git log -- <allowed_files>` reflects only what has actually landed on the allowed paths, which is exactly the signal the idempotency guard needs. See `references/manual-single-preflight.md` for the full triple (idempotency + brief guard + 27B scope check).

### Dispatch strategy: how many runs fit in one 27B session

A single 27B subagent session has a hard context-window limit. Empirical evidence from 2026-06-19: dispatching 7 sequential `manual_single` runs into ONE 27B session hit "13 compacted messages" and the session was auto-aborted mid-run (after Round 02, before Round 03). The total elapsed wall time was ~4.5 hours for what should have been 7 short runs.

**Rule of thumb**:
- **One target per session**, regardless of mode (`daily_cron`, `manual_single`, `manual_multi_round`). A `manual_multi_round` with N rounds is acceptable in one session only if N is small (≤3) AND each round is brief (no heavy review_gate work in every round).
- **N independent `manual_single` runs = N sessions**. Do NOT merge them into a single brief and dispatch once.
- **Symptom of overload**: 27B reports `summary generation was unavailable, this is a best-effort deterministic fallback for N compacted message(s)`. As soon as you see this in `notify_on_complete` output, treat the remaining rounds as lost and re-dispatch from the last confirmed commit.
- **Dispatch hygiene**:
  - Before dispatch, run `git log -1 --oneline` and confirm the last commit hash matches the expected last successful round. This is your rollback anchor if the session is auto-aborted.
  - After dispatch, check `git log --oneline -N` against `N` expected commits. If short, the session died early; re-dispatch the missing rounds.
  - **For heavy review_gate work** (GLM + Codex + crystallize), plan for ≥10 min per round wall time. A 7-round manual_multi_round with high-tier review per round is realistically 2-3 hours minimum, not 30 min.

If 主公 explicitly says "全部 N 项逐项落地" (N≥4), do **not** dispatch all N in one brief. Pre-write N separate `/tmp/qingshe_F{N}_brief.md` files and dispatch one at a time. Use the sequence: write brief → preflight check (bash ~/.hermes/scripts/preflight_per_round_check.sh --brief <file>) → dispatch → wait for notify_on_complete → write next brief → preflight next → dispatch next. The orchestration cost (each dispatch ~30 s) is trivial compared to the cost of restarting from a 4-hour context-crash.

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

## Preflight: Trace Namespace

Before any manual_multi_round or manual_single run that writes `trace_*.json`:

1. Check `~/.hermes/reports/agent_artifacts/<today>/` for existing `trace_*.json` from daily_cron or earlier runs.
2. If found, archive to `<today>/daily_cron_<HHMMSS>/` (preserve commit hashes recorded in `trace_*.json`).
3. Only then write manual run's `trace_01..05.json` without collision.

**Why**: dispatcher cron and manual runs share the same `trace_<NN>.json` naming. Without preflight, manual run can silently overwrite daily_cron evidence, breaking postmortem chains and corrupting wiki-record traceability.

**Reference**: see `references/trace-namespace-preflight-2026-06-19.md` for the 2026-06-19 incident (manual_multi_round trace_01..05 collided with daily_cron trace_01/02; preflight solved it).

## Review Gate Outage Handling

If `scripts/review_gate.sh --tier high --uncommitted` returns FAIL during a run, follow this escalation:

1. **Do not auto-commit and do not "skip and continue"**. Pause the run. Auto-bypass gate is a governance violation.
2. **Escalate to Zhuque** (L4 governance) for root-cause analysis + recovery plan. Concurrent diagnostic may run in parallel.
3. **Concurrent diagnostic commands**:
   - `bash scripts/glm_review.sh --paths <harmless-file>` (without `--uncommitted`) to capture provider error body
   - `env -u CODEX_API_KEY codex doctor` to confirm Codex OAuth path
   - Capture `body_only` from `glm_review.sh` to a review artifact (script must persist it)
4. **GLM-5.2 HTTP 422 root cause** (verified 2026-06-19, NOT transient):
   - If `scripts/glm_review.sh` has Python heredocs inside `$(...)` with a spurious trailing `)` on the opener line (e.g. `<<'PY')` instead of `<<'PY'`), the heredoc body gets captured as the request body string instead of being executed. Provider returns 422 `{"detail":[{"type":"json_invalid","loc":["body",1],"msg":"JSON decode error","input":{},"ctx":{"error":"Expecting value"}}]}`.
   - Diagnosis: print `body_only` and check whether it contains Python source (e.g. `import json, sys`) — if yes, that's the bug.
   - Fix: remove trailing `)` from `<<'PY')` opener lines. Variant A (with `)`) → 422; Variant B (without) → 200.
5. **Codex HTTP 401 root cause** (verified 2026-06-19):
   - `CODEX_API_KEY=*** env sentinel makes Codex CLI 0.141.0 route to `api.openai.com` Responses API-key auth instead of ChatGPT OAuth. Provider returns 401 `Incorrect API key provided: codex-ap****rver`.
   - Diagnosis: `codex doctor` shows wrong endpoint; `env -u CODEX_API_KEY codex doctor` shows ChatGPT OAuth websocket OK.
   - Fix: 不得直接调用 `scripts/codex_review_gate.sh`；统一通过 `scripts/review_gate.sh`。原修复 line ~596: only strip `CODEX_API_KEY` when it matches the `codex-app-server` sentinel — do **NOT** unconditionally `env -u`, which breaks real API-key setups.
6. **Accept Round 01 governance exception** if ALL of:
   - commit is test-only / docs-only, no dispatcher or production behavior change
   - post-hoc GLM direct review on the same diff returns PASS_WITH_NOTE
   - explicit wiki / trace / commit metadata marks: `review_gate=skipped: <reason>`, `posthoc_review=<reviewer>: <verdict>`, `governance_note=<why exception is safe>`, `followup=rerun review_gate after provider restored`
7. **Do not amend the commit message** after trace/wiki reference its SHA. Mark exception in the run-level wiki entry instead.
8. **Timebox recovery**: 10–30 min max. If still failing, escalate back to user with 3 options (continue with degraded path / hold / revert).

**Reference**: `references/review_gate_outage_2026-06-19.md` for the full 2026-06-19 incident root-cause + recovery transcript.

## Daily Flow

1. Pick one target only.
   - **Before picking, read recent traces.** A proposer that sees past candidates' full traces proposes better next targets than one reading only scores (Meta-Harness, arXiv 2603.28052). Read the most recent 3 days' `~/.hermes/reports/agent_artifacts/<date>/trace_*.json` and the `raw_output_log` they point at — look for the stage that failed last time (a `quick_validate` miss means the skill never triggered; a `grader` miss means a required field dropped; a `comparator` loss means a candidate that scored but regressed). The next target should address the most recent unresolved failure mode, not redo a green path.
2. On even Asia/Shanghai dates, choose an optimization target from frequent or high-cost daily workflows.
3. On odd Asia/Shanghai dates, choose a bugfix target from failures, review findings, cron errors, or repeated manual corrections.
   - **Prefer healing-loop recurrences.** Before falling back to a generic cron error, run the recurrence scanner to rank heal pitfalls by recent recurrence:
     ```bash
     python3 scripts/heal_pitfall_recurrence_scan.py --days 7 --min-hits 2 --format md
     ```
     Take the top-ranked pitfall class as the day's bugfix candidate. A recurring heal pitfall (≥2 cross-day hits in 7d) is a stronger bugfix signal than a single fresh `last_status=error`: it means the same root cause kept slipping past dedup into a new run. Lift that pitfall's root cause as the day's bugfix target (fix the class, not the individual cron job). This closes the loop between the two feedback rings — the heal ring's recurrence rate feeds the evolution ring's target ranking. If the scanner returns no hits, fall back to manual reading of `skills/devops/hermes-cron-health-watcher/references/*.md` and `skills/devops/hermes-cron-ops/references/*.md`, then to generic cron errors.
4. **Confirm execution tools are available.** At minimum one of: `delegate_task`, `terminal`/bash, `cronjob`, or Kanban dispatcher. If none of these tools exist in the current session, switch to **write-only mode**: produce the Brief, write the wiki record as `blocked`, and skip all execution steps (5–7). Do not guess at a fix or fabricate a dispatch.
5. Build a measurable baseline or reproduction before patching.
6. Run one small candidate loop at a time:
   - snapshot allowed files
   - baseline or repro
   - candidate patch
   - bounded eval or regression check
   - keep only if metrics improve or the repro is fixed
   - otherwise restore and record discard
7. After run, write daily experience record under `skills/rainevo/memory/macwiki/ai/自动进化/YYYY-MM-DD.md` and update `index.md`. These are runtime records, not source commit paths.
8. Wiki record is **mandatory** for every run. If no target found, outcome is `no_change` with explanation. Do not return `[SILENT]`.

## Round Isolation

For manual multi-round optimization requests, treat each round as a separate source landing checkpoint inside one run. This checkpoint boundary exists for source cleanliness, verification, and commit sequencing; it is not a separate AI wiki entry. The full pre-next-round checklist and stop conditions live in `references/round-isolation.md`.

### When `scripts/review_gate.sh` fails mid-sequence

If a round's gate returns FAIL because reviewers (GLM / Codex) are unavailable, do not auto-proceed and do not let 27B bypass the gate. The first action is **escalate to Zhuque** (L4 governance decision). Reference: `references/manual-multi-round-preflight.md` §3 has the full disposition matrix (scenarios A/B/C/D by risk and reviewer state). Scenarios B (dispatcher behavior change) and C (permanent reviewer outage) require explicit 主公 sign-off before any further rounds run.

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

- `skills/rainevo/memory/macwiki/` is gitignored runtime memory. Wiki records are no-git experience records — no wiki commit, rollback, or nested gate steps.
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

Baihu (dispatcher target) defaults to deepseek-v4-flash (opencode-go, 2026-06-27 P0 fix — qwen27b only as fallback). The full tier description, endpoint, and the 12B-removal rationale live in `references/model-tiers.md`. SKILL.md holds only the model name and the routing note; the endpoint stays in the reference to keep `SENSITIVE_NETWORK` lint quiet in the contract file itself.

**2026-06-27 AE-21 fix**: qwen27b GGUF thinking capability → empty `content` field. Default changed from qwen27b to deepseek-v4-flash. See §AE-21 for full root cause and disposal pattern.

## Patch Loop

0. **MANDATORY preflight: `scripts/review_gate.sh` must be functional before any write.** Specifically:
   - Run `bash scripts/review_gate.sh --tier low --uncommitted` on a NO-OP diff (e.g., `touch /tmp/preflight_test_file && rm /tmp/preflight_test_file`) to confirm the gate can complete and reach auto-commit
   - If gate returns FAIL: STOP. Do not proceed. Do not apply any patch. Escalate to 朱雀 for review_gate diagnosis (per `references/review-gate-outage-playbook.md` from F7)
   - If gate returns PASS: proceed to step 1
   - **Exception**: test-only changes (allowed_files all in `tests/`) may proceed with reduced gate, but MUST document the reduced-review path in trace (per Round 01 governance note 2026-06-19)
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
8a. **27B Broken pipe retry-with-backoff** (E2 收口, cross-ref pitfall 21 + `references/27b-broken-pipe-delegate-path.md`).
    When a 27B model call (llama-server via httpx/aiohttp keep-alive) produces `[Errno 32] Broken pipe`, httpx `ConnectionError`, or `API call failed after N retries`:
    - Do NOT treat this as a candidate failure (`exit 0` immediately). The Broken pipe is a client-side keep-alive stale-connection issue, not a model/eval failure.
    - **Retry once with backoff**:
      ```bash
      if [[ "$rc" -eq -9 || "$rc" -eq 137 ]] || echo "$stderr" | grep -qi "Broken pipe\|ConnectionError\|API call failed after"; then
        echo "[RETRY] Broken pipe, sleeping 30s then retrying once" >> "$run_log"
        sleep 30
        # retry the model call / evaluation step
      fi
      ```
    - **2 consecutive Broken pipe failures** → do NOT keep the candidate. Outcome `BLOCKED`, write wiki record with `reason: 27B_broken_pipe_persistent`, and do NOT commit.
    - Equivalent pitfall 14 A1 template (SIGKILL retry) extended for Broken pipe detection.
    - **Diagnostic cross-ref**: See `hermes-cron-ops SKILL.md §Pitfall 21` for the full 5-step Broken pipe vs LLM-backend differentiation. The key invariant: `curl quick chat 200` + `LLM server log 0 chat requests` in the time window = client-side stale connection, NOT a model failure.
10. **Write the round's trace** to `~/.hermes/reports/agent_artifacts/<date>/trace_<NN>.json` before moving to the gate. No round is complete without a trace file.
11. Run fresh verification plus `scripts/review_gate.sh --uncommitted` before git landing. For medium-high risk, set `REVIEW_TIER=high` so the unified gate performs double review.
12. **【派工后立即 review+commit · 时效铁律，主公 2026-06-20 固化】** Subagent 回执 1 turn 内立即触发 review_gate + auto-commit + trace+wiki。**不堆**——产物在 working tree 堆着不收 = governance violation。回执 polling 不算"立即"（notify_on_complete 触发的同一 turn 内执行 review_gate + commit 即合规）。反例：subagent 跑完报告"已 DONE"但大象等下一会话才 review_gate → governance violation。

Task notes live under `ai/autoresearch/tasks/`. Runtime artifacts go under `run/autoresearch/` or `reports/agent_artifacts/`.

## 每轮一个主假设（操作纪律）

每轮派工 Brief 必须遵守「一轮一个主假设」纪律。这是防止 subagent 上下文膨胀、越界执行、多假设混合 commit 的根本约束。

### 纪律规则

1. **每轮 Brief 必须包含**：
   - `## 本轮假设` — 本轮唯一的主假设（待验证的猜想 / 待修复的根因 / 待实现的变更）
   - `## 本轮不碰` — 本轮被排除的范围（文件、模块、功能、副作用）
2. **一轮只验证一个假设**。即使有多个相关猜想，也只选一个主假设进本轮 Brief。
   - 其他候选假设写到 `pending_hypotheses` 段供下轮使用，**不在本轮执行**。
   - 例外：AE-5 场景（subagent 发现根因 fix 超出 brief 字面但路径在 allowed_files 内）→ 接受并标注。
3. **排他性约束**：`本轮不碰` 列出的路径/模块/操作，subagent 不得触碰。
   - 大象派工前必须用 `scripts/preflight_per_round_check.sh` 验证两个字段都存在。
   - 如果 Brief 通过了 preflight 但 subagent 仍碰了「本轮不碰」的内容 → governance violation，按 Pitfall AE-5 处置。

### Brief 模板格式

```markdown
## 本轮假设
<一句话描述本轮的主假设。如：>
- 候选池未考虑 30 分钟 K 线信号 → 本轮加入该特征后验证收益提升
- dispatcher parse_baihu_output 无法识别 HTTP 429 → 本轮加正则匹配

## 本轮不碰
- <本轮绝对不改的文件/模块>
- <本轮绝对不做的操作>
- <即使相关也留给下轮的内容>
- 本轮不改：provider 配置、cron 定义、权限、DB
- 本轮不做：架构变更、模型替换、数据迁移
```

### 派工前 preflight 检查（必执行）

大象派工前（或 dispatcher 生成 brief 后）必须调用：

```bash
bash ~/.hermes/scripts/preflight_per_round_check.sh --brief /tmp/qingshe_brief.md
```

- 返回 0 = PASS → 可以派工
- 返回 1 = FAIL → 补写缺失字段后重试，不得跳过

如果 dispatcher 自动生成 brief，应在 brief 写入后立即调用此脚本检查；检查 FAIL 时 dispatcher 应终止本轮派工并在 wiki record 记录 `blocked`，注明原因。

### 参考
- 实现脚本：`~/.hermes/scripts/preflight_per_round_check.sh`
- 本纪律来源：主公 2026-06-30 P0#2 —「每轮一个主假设」操作纪律
- 反例：历史 multi_round 中 27B 同时修 dispatcher + trace + brief 三个问题 → 上下文膨胀、误标 failure_type → 需要回想哪个假设驱动了哪个变更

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

**Round 1 of 2026-06-19 was the last accepted-without-gate exception. All future medium-high rounds require gate PASS, period.**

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
- Treating macwiki AI wiki as git evidence; trying to commit/rollback wiki records.
- **Leaving stale script references** after refactor/rename — grep full file for old names, fix all matches before run completes.
- **Returning [SILENT] instead of wiki record** — outcome is `no_change` with explanation, never silent.
- **Unverified write-only records** — verify with `read_file` even in tool-gap fallback.
- **Dispatching without execution tools** — outcome `blocked`, list missing tools, write wiki. See `references/2026-06-13-tool-gap-fallback.md`.
- **Dispatcher Broken pipe fallback** — When cron dispatcher → qingshe pipeline fails (Broken pipe / 27B down / timeout), fall back to direct `delegate_task` from main session. See `references/dispatcher-fallback-manual-delegate.md`. Verified 2026-06-18 (3 rounds, all successful).
- **Dispatcher 超时 ≠ qingshe 失败** — dispatcher 的翻译后处理（baihu）可能因 27B Broken pipe 超时，但 qingshe 实际已完成执行（有 trace + commit）。先检查 `trace_*.json` 和 `git log` 再决定是否重跑。见 `references/dispatcher-fallback-manual-delegate.md §场景二`。
- **Using `~/` or `$HOME`-relative wiki paths from cron subagents** — See `references/ai-wiki-path-anti-pattern.md` (real precedent: 2026-06-11 / 06-12 records polluted the source repo in `3d36729`).
- **Marking GLM 422 as transient without checking provider error body** — 2026-06-19 zhuque initially guessed "transient" but the real root cause was 3 spurious `)` on heredoc opener lines in `glm_review.sh`. Always capture `body_only` and inspect before deciding transient vs persistent. If body contains Python source instead of JSON, it is the heredoc bug.
- **Brief author using `***` as a placeholder token** — markdown renders `***` as bold+italic start, truncating the embedded shell command. Verified 2026-06-19 (4 brief rewrites before catching). Use `$VAR`, `<PLACEHOLDER>`, or escape the placeholder inside a code block.
- **Unconditional `env -u CODEX_API_KEY` in `codex_review_gate.sh`** — breaks setups that genuinely need a real API key. Match-and-strip the `codex-app-server` sentinel only. Verified 2026-06-19 by Codex independent review (P2 portability finding).
- **Treating 0-byte start marker as SIGKILL evidence in dispatcher fallback** — 2026-06-20 E3 root-cause: line `: > "$RUN_MARKER"` (truncate/create 0-byte file) is the design output of run-scoped freshness marker, NOT SIGKILL evidence. fallback path that triggers manual_single on "marker exists + no trace past timeout" misclassifies every healthy run. **Diagnostic fingerprint** (any ≥3 confirms): (a) start marker exists, exactly 0 bytes, mtime = expected launch time; (b) `log show hermes-cron \| auto_evolution` window has NO hermes/qingshe SIGKILL; (c) actual SIGKILL hits in the window are unrelated (e.g. `mdworker.shared sent by mds[121]`); (d) Python/child PID launched near marker mtime and lived for many minutes. **Fix**: dispatcher must write `STATUS_FILE="${BRIEF_DIR}/${RUN_ID}.status.json"` heartbeat at phases `marker_created / prewarm_start / prewarm_ok / prewarm_failed / qingshe_spawned / qingshe_wait_done / final_*`; fallback gate must require (cron output rc=-9/137) OR (launchd hermes/qingshe SIGKILL) OR (status timeout + qpid dead + no trace/commit) before triggering manual_single. Full recipe: `references/dispatcher-marker-only-sigkill-false-positive.md`. Fixed by commit `31b3220c`.

- **Trusting the executing agent's report of "review_gate FAIL: GLM 422 + Codex 401" without checking both errors independently** — 2026-06-19 the 27B report conflated a transient / persistent distinction. Always run the diagnostic commands (steps 3–5 in §Review Gate Outage Handling) yourself before deciding the cause.

- **27B idle sleep causing mid-task Broken pipe** — llama-server `--sleep-idle-seconds 300` 导致长任务中后段 httpx stale connection。prewarm 只保护第一跳，详见 `references/27b-broken-pipe-delegate-path.md`。
- **Dispatch via `hermes --profile X chat -q "$(cat <<EOF ... EOF)"` triggers bash parse error** — nested double-quotes inside `$(...)` plus a `<<'EOF'` heredoc confuse bash; you get `bash: unexpected EOF while looking for matching ')'` and zero bytes reach the model. **Fix**: write the brief to `/tmp/<name>.md` via `write_file`, then dispatch with `hermes --profile X chat -q "$(cat /tmp/<name>.md)" --yolo`. Verified 2026-06-19 (initial 朱雀 dispatch failed with bash parse error; switching to file-based handoff worked first try).
- **`codex review --uncommitted` cannot combine with a positional `[PROMPT]` argument** — Codex CLI 0.141+ returns `error: the argument '--uncommitted' cannot be used with '[PROMPT]'`. The current `scripts/codex_review_gate.sh` codex-cli branch (line ~600) calls `codex review -c "model=..." "$@"`; when `$@` contains both `--uncommitted` and a PROMPT the call fails before review even runs, so Codex "fallback" silently no-ops. Two valid patterns: `--uncommitted` alone (Codex uses its built-in review prompt) OR `--commit HEAD` with a custom PROMPT — never both. **FIXED 2026-06-19 F1** in `scripts/codex_review_gate.sh`.
- **`scripts/codex_review_gate.sh` LOCAL_FAIL_CLOSED early-exit (line ~540) silently bypasses Codex** — when `IS_UNCOMMITTED_REVIEW=true` and the worktree has no diff/stat, the script writes `fail: no uncommitted changes to review` to `$REVIEW_DIR/review_output.txt` and `exit 1`s **before** ever calling `codex review`. **FIXED 2026-06-19 F1**: clean-state (no tracked + no untracked changes) now returns `PASS` with reason `"no uncommitted changes to review"` (exit 0); only the untracked-only case still `FAIL`s (exit 1, fail-closed). Verdict file distinguishes the two via `"backend": "local-fail-closed"` + `"reason"` field.
- Compressing the execution trace to a score/summary — full stdout to sibling `.log`, never truncate. See `references/meta-harness-rationale.md`.
- Judging by a single eyeballed number — three stages (`quick_validate` → `grader` → `comparator`), no speculative landing.
- Skipping the trace for a discard — `decision: restore` traces are the lessons that stop the next run from proposing the same dead end.
- **Judging 27B scope from `git status` instead of `git diff --cached`.**
  When 27B finishes a `manual_single` run, the working tree often contains
  pre-existing modifications from earlier sessions (e.g. `git stash@{0}:
  pre-F1-f7: all other work` left over from prior cron runs, profile-config
  drift, `untracked files` from other workflows). `git status --short` shows
  ALL of these, so a quick read makes 27B look like it edited 22 files when
  `git diff --cached --stat` (which only shows the staged portion of 27B's
  actual commit candidate) shows only the 3 files the brief allowed.
  **Rule**: before judging 27B out-of-scope, run
  `git diff --cached --stat` to see exactly what is staged for commit. If the
  staged set matches the brief's `allowed_files` list, 27B behaved correctly
  and the rest is pre-existing working-tree noise. Use
  `git diff --stat HEAD` (vs `git diff --cached --stat`) to see what would
  actually land if a commit happened right now.
  **Verified 2026-06-19**: F3 run looked like 22 files changed;
  `git diff --cached --stat` showed 3 files matching the brief; rest was
  `stash@{0}` pre-existing work.
- **Dispatching N independent `manual_single` runs in one 27B session.**
  A single 27B subagent session has a hard context-window limit. Empirically,
  7 sequential `manual_single` runs in one session hit "13 compacted
  messages" and the session was auto-aborted mid-run (after Round 02,
  before Round 03). Total elapsed wall time was ~4.5 hours for what should
  have been 7 short runs. **Rule of thumb**: one target per session. If 主公
  says "全部 N 项逐项落地" with N≥4, pre-write N separate brief files
  (`/tmp/qingshe_F{N}_brief.md`) and dispatch one at a time using
  notify_on_complete — do NOT merge into one brief.
  See SKILL.md §Run Modes → "Dispatch strategy".

## Pitfalls (实战 2026-06-19 auto-evolution 5 轮 manual_multi_round)

### Pitfall AE-1：manual run 写 trace_01..05 与同日 daily_cron trace 冲突 → 必须 preflight archive

- **坑**：当 manual_multi_round 想要写 `trace_01.json`..`trace_05.json` 到 `~/.hermes/reports/agent_artifacts/<date>/`，而同日 daily_cron dispatcher 已经写过 `trace_01.json` / `trace_02.json`（daily_cron 在 05:00 跑），manual run 直接覆盖会丢失 daily_cron 历史。不能让 27B / 青蛇在 subagent 里 silent overwrite——这是数据丢失。
- **症状**：
  - manual run 写到 `trace_01.json`，但 daily_cron 的 `trace_01.json`（含 commit `adc008c8`）被静默覆盖
  - 当日 daily_cron 报告找不到了，但 cron `last_status=ok` 报"成功"
  - 月度回溯时 daily_cron 行为不可恢复
- **修法——大象 preflight 2 步**：
  1. **归档 daily_cron trace** 到 `~/.hermes/reports/agent_artifacts/<date>/daily_cron_<HHMMSS>/`（用 dispatcher 启动时间戳）：
     ```bash
     cd /Users/loyuruan/.hermes/reports/agent_artifacts/<date>/
     mkdir -p daily_cron_$(date +%H%M%S)
     mv trace_*.json daily_cron_*/ 2>/dev/null
     mv auto_evolution_<date>_<HHMMSS>_*.md daily_cron_*/ 2>/dev/null
     mv auto_evolution_<date>_<HHMMSS>_*.log daily_cron_*/ 2>/dev/null
     ```
  2. **brief 显式写明**："本 manual run 可写 `trace_01..05.json`，已有 daily_cron trace 已归档到 `daily_cron_<HHMMSS>/`"
- **brief 模板加段**（派工前大象必写）：
  ```markdown
  ## Trace 冲突 preflight（已执行）
  - daily_cron trace 已归档到 `daily_cron_<HHMMSS>/`
  - manual run 可写 `trace_01.json`..`trace_05.json`
  - **禁止** 覆盖 `daily_cron_*/` 下的任何文件
  ```
- **反例信号**：brief 没提 trace 冲突 → 27B / 青蛇可能静默覆盖；`ls` 看到 `trace_01.json` 但 `git log <date>` 找不到对应 commit → 已被覆盖

### Pitfall AE-2：GLM-5.2 对 bash heredoc-in-$(...) 模式 diff 有 false positive

- **坑**：`glm_review.sh` 调 GLM-5.2 review 一段修改 Python heredoc opener line（去掉 spurious `)`）的 diff → GLM-5.2 报 FAIL，理由"bash 语法被破坏"或"heredoc quoting 变更"。**但客观证据全部反驳**：bash -n 通过 + VARIANT 实验证明 fix 有效 + GLM 自己 200 OK 才让 fix 生效。
- **根因**：
  - GLM-5.2 对 bash heredoc 嵌在 `$(...)` 内的模式理解有盲区——它看到 `<<'PY' ... PY` 的 opener/closer 结构，但不会分析 opener line 末尾的 `)` 是否影响 command substitution 边界
  - GLM 把 `)` 当作纯字符串而非语法边界
  - 在复杂 bash 模式（heredoc + $() + escape）上 GLM 误报率高
- **修法——3 步反驳证据**：
  1. **bash -n 验证**：`bash -n scripts/<file>.sh` → exit 0
  2. **VARIANT 实验**：保留 `)`（capture heredoc body 作为字符串）vs 去掉 `)`（capture Python 脚本输出）→ 对比输出
  3. **GLM 自己 200 OK = 修复有效**（最关键）：如果 GLM 改前 422、改后 200 → fix 必然正确
- **结果处理**：
  - **接受 commit + 标注 GLM false positive**（不强行要 GLM PASS）
  - wiki entry 写：
    ```markdown
    - review_gate: skipped
    - review_gate_reason: GLM-5.2 false positive on bash heredoc-in-$(...) diff
    - rebuttal: bash -n pass + VARIANT experiment + GLM 200 OK after fix
    - independent_review: Codex (GPT-5.5) PASS
    ```
  - 下次同类 diff **同时取 Codex 第二意见**（不仅 GLM）
- **反例信号**：GLM review 报 FAIL 但理由含糊（"syntax"/"quoting"/"breakage"等）+ bash -n 通过但 GLM 说"语法破坏" + GLM 200 + GLM FAIL 矛盾 → 必有 GLM 误判

### Pitfall AE-3：Codex CLI 401 是 `CODEX_API_KEY` env 污染，非额度未恢复

- **坑**：当 shell 环境里有 `CODEX_API_KEY=*** sentinel 匹配 `codex-app-server`）`时，Codex CLI 0.141.0 优先走 `api.openai.com` Responses API-key auth 分支，把 sentinel 当作真 OpenAI key → 返回 `401 Incorrect API key provided: codex-ap****rver`。**不是 Codex 额度未恢复**——主公 2026-06-16 决策"19号恢复"已发生，但 env 变量让 Codex CLI 走错 auth 路径。
- **根因**：
  - Codex CLI 0.141.0 在有 `CODEX_API_KEY` env 时优先用它当 OpenAI API key（而不是走 ChatGPT OAuth）
  - 主公机器 ChatGPT OAuth 是登入状态（`codex login status` → "Logged in using ChatGPT"）
  - 但 `CODEX_API_KEY=*** 让 CLI 走错分支
- **症状**：
  - Codex review 报 `401 Unauthorized` + `Incorrect API key provided: codex-ap****rver`
  - `env -u CODEX_API_KEY codex doctor` 立即恢复（auth configured, websocket connected HTTP 101）
- **修法——Codex 走 OAuth 登录的 2 种方式**：
  1. **修 review_gate wrapper 加 `env -u CODEX_API_KEY` 隔离**（推荐，不动 .env）：
     ```bash
     # 禁止直接调用 codex_review_gate.sh。codex-cli 分支（统一用 review_gate.sh）
     run_with_timeout "$REVIEW_DIR/review_output.txt" \
       env -u CODEX_API_KEY "$CODEX_BIN" review -c "model=\"$CODEX_CLI_REVIEW_MODEL\"" "$@"
     ```
     注意：是 `env -u CODEX_API_KEY <cmd>`，不是 `env -u CODEX_API_KEY=*** set env 语法）。
  2. **更稳的修法——条件式 sentinel stripping**（2026-06-19 实战）：
     ```bash
     # 仅 strip sentinel value（不影响真实 key）
     if [[ "$CODEX_API_KEY" == "codex-app-server" ]]; then
         unset CODEX_API_KEY
     fi
     ```
     优点：保留真实 key 用于 CI/API-key-only 部署；缺点：仍动 .hermes wrapper code（但比改 .env 轻）
- **诊断 3 步**：
  1. `echo "CODEX_API_KEY length: ${#CODEX_API_KEY}"` → 看是否真的有 env 变量
  2. `env -u CODEX_API_KEY codex doctor` → 看是否恢复
  3. `env -u CODEX_API_KEY codex review --commit HEAD <file>` → 独立验证
- **反例信号**：Codex 报 401 + "Incorrect API key provided: codex-ap****rver" → 几乎肯定是 env 污染；`codex login status` 显示 "Logged in using ChatGPT" 但 `codex review` 仍 401 → env 污染

### Pitfall AE-4：review_gate 跳过时的 governance exception 协议

- **坑**：当 review_gate 不可用（GLM 422 + Codex 401）时，27B / 青龙 仍 commit 改动（"manual commit"）——这违反 skill § Medium-High Acceptance 第 5 条"High-tier unified gate passes"。**但完全 revert 改动**（如 Round 01 test-only + pytest 7/7 pass）会浪费已验证的修复。
- **协议**——5 段必须写到 wiki entry：
  1. **review_gate=skipped** + reason（GLM 422 + Codex 401）
  2. **posthoc_review** + reviewer（GLM-5.2 direct API 调同一 diff）+ verdict
  3. **fresh_verification** + command + result（如 `pytest tests/X.py -q -o 'addopts='` 7/7 pass）
  4. **governance_note**（解释为何接受违规）：
     - test-only 改动，未改业务行为
     - posthoc 证据干净（无阻断风险）
     - 后续 followup 已安排（修 review_gate 后补跑）
  5. **followup**：具体修复任务（如"rerun formal review_gate after Qinglong restores Codex env isolation / GLM diagnostics"）
- **不接受 governance exception 的情况**：
  - 改动涉及 dispatcher / cron / 业务逻辑（不能跳过 high-tier gate）
  - 改动引入新行为变更（不只是 test 修复）
  - 没有 posthoc 独立证据（仅凭"看起来对"接受）
- **revert 而非 exception**：
  - 改动涉及 SQL/迁移/权限/provider → 必须 revert，等 gate 恢复重做
  - 改动无法用 post-hoc 证据反驳（不是 test-only）→ revert
  - 主公显式说"revert" → 听主公
- **关键**：**不** amend commit message（保持 SHA 稳定，方便 trace/wiki 引用）；在 wiki / summary 标注即可
- **真实范本**（2026-06-19 Round 01 acf120dd）：见 § 5 节"Round 01 处置"。

### Pitfall AE-5：27B 越权 fix 超出 brief 字面范围 → 大象 2 件套 path 抽查

- **坑**：派 27B 修 GLM 422 brief 写"只加 diagnostics"，但 27B 跑完发现真根因是 heredoc 多余 `)`（不是 transient），并主动 fix 根因。commit 改了 brief 范围外的"heredoc opener 删 `)`"——brief 字面没要改。
- **判断**：
  - **如果改动在 allowed files 列表内**（如 `scripts/glm_review.sh`）→ **接受**（根因 fix 优于症状 fix）
  - **如果改动跨出 allowed files** → 按 Pitfall 41 越界 commit 处理
- **brief 写"允许改动路径"必须精确**：
  ```markdown
  ### 边界
  - **允许改动路径（必填）**：
    - `scripts/glm_review.sh`：可加 diagnostics / 修 GLM 422 根因
    - `scripts/codex_review_gate.sh`：禁止直接调用。可改为 review_gate.sh wrapper 中添加 env -u 隔离
  - **禁止改动路径**：
    - `scripts/cron/no_agent/auto_evolution_dispatcher.sh`：本轮不动
    - `tests/`：本轮不写新 test
  ```
- **2 件套 path 抽查**（大象必跑）：
  ```bash
  git show <sha> --stat --name-only
  # 对账 allowed files: 应在 allowed list 内
  # 越界: dispatch.sh / tests/ 不应在 commit 里
  ```
- **2 件套发现越界但 commit 内容正确**：
  - 大象接受 + 在 wiki 标注"超 brief 字面但 fix 根因"
  - 后续 brief 加"允许修复根因（即使超出 brief 字面）"条款
- **2 件套发现越界 + commit 内容错误**：
  - revert（`git revert <sha>` 或 `git reset --hard <prev-sha>`）
  - 重新派 brief 严格按字面

### Pitfall AE-6：review_gate 工具改完的立即验证（鸡生蛋规避）

- **坑**：不得直接修改旧 gate 脚本（如 `scripts/codex_review_gate.sh` 加 `env -u` 或 `scripts/glm_review.sh` 改 header）后用自身验证——fix 没生效时 gate 也跑不通。鸡生蛋。
- **修法——3 步独立验证**（不靠 review_gate）：
  1. **bash 语法检查**：`bash -n scripts/<file>.sh` → exit 0
  2. **直接 curl API**（绕开 review_gate）：
     ```bash
     # GLM
     bash scripts/glm_review.sh --paths tests/test_X.py 2>&1 | tail -20
     # Codex
     env -u CODEX_API_KEY codex review --commit HEAD
     ```
  3. **再跑 review_gate**（这时 fix 生效 + review 跑通）：
     ```bash
     REVIEW_TIER=high CODEX_REVIEW_PATHS='<fixed file>' \
       bash scripts/review_gate.sh --uncommitted
     ```
- **如果 step 2 fail**：改 header 不对 → 看 stderr 具体错误，不自己改别的，先报大象
- **如果 step 2 pass 但 step 3 fail**：review_gate 二级逻辑出问题（如 pathspec 解析）→ 看 review_gate 输出
- **不要**直接跑 step 3（review_gate 改完用自己验证 = 鸡生蛋）

### Pitfall AE-7：API non-200 错误体必须持久化（避免"transient vs persistent"反复争议）

- **坑**：API 返回 422 时 `glm_review.sh` 只折叠为 `GLM API HTTP 422`，不保存 provider error body。下次重试如果 200 → 无法复盘"上次 422 是 transient 还是 persistent"，只能猜。
- **症状**：
  - 422 第一次发生 → 没保存 body → 无法确认 provider 真实原因
  - 重试后 200 → 不能区分"transient"和"persistent + 偶发"
  - 后续判断"要不要改 header / 改 endpoint"靠猜 → 可能改错
- **修法——保存 sanitized provider error body 到 review artifact**：
  ```bash
  if [[ "$http_status" != "200" ]]; then
    local sanitized_body
    sanitized_body=$(printf '%s' "$body_only" | head -c 500 | tr -d '\0' | tr '\n' ' ')
    echo "{\"verdict\":\"FAIL\",\"reasons\":[\"GLM API HTTP $http_status: $sanitized_body\"],\"risks\":[\"review unavailable\"]}"
    if [[ -n "${REVIEW_DIR:-}" ]] && [[ -d "$REVIEW_DIR" ]]; then
      printf 'GLM provider error body (sanitized, first 500 chars):\n%s\n' "$body_only" \
        > "$REVIEW_DIR/glm_provider_error.txt" 2>/dev/null || true
    fi
    return 0
  fi
  ```
- **要点**：
  - 用 `printf + head -c 500` 截断（避免超大 body 撑爆文件）
  - `tr -d '\0'` 删 null 字节（某些 API body 含 null）
  - `tr '\n' ' '` 替换换行（JSON 单行输出更友好）
  - 仅当 `REVIEW_DIR` 是目录才写文件（避免污染 /tmp）
- **实战效果**（2026-06-19 review_gate 修复）：
  - 加 diagnostics 后捕获到真根因：`{"detail":[{"type":"json_invalid","loc":["body",1],"msg":"JSON decode error","input":{},"ctx":{"error":"Expecting value"}}]}`
  - 立即定位为 heredoc 多余 `)` 导致的 JSON 解析失败
  - **没有 diagnostics 永远无法复盘**——下次同 transient 422 还会重复同样讨论

### Pitfall AE-8：独立 review 用 `codex review --commit HEAD` 找 P2/P3（2026-06-19 实战）

- **坑**：fix review_gate 工具时 27B 自己写的 diagnostics + env 隔离代码含 2 个真 bug（Codex 评审找出来）：
  - **P2**：diagnostics 里 `printf "%s" "$body_only"` 没转义引号 → 错误体含引号破坏 JSON 输出
  - **P3**：artifact 写的是未截断的 body（不是 sanitized）
  - **P2**：无条件 `env -u CODEX_API_KEY` 误伤真实 key 的环境（应仅 strip sentinel）
- **修法**：
  1. **fix 完成后立即跑 `env -u CODEX_API_KEY codex review --commit HEAD`** → 独立 Codex 评审 找 P2/P3
  2. v2 fix → 再跑 `codex review --commit HEAD` → clean PASS
  3. 把 Codex P2/P3 一起修了再 commit（v2 commit）
- **价值**：patch 作者自我审视容易漏边界 case（自己写的代码看着都对）；独立 review 找 P2/P3 是 patch 作者没看到的角度
- **brief 模板加段**（让 27B 跑完自己的 fix 后主动跑 `codex review --commit HEAD`）：
  ```markdown
  ### Step 7.5: 独立 Codex 评审（找 P2/P3）
  env -u CODEX_API_KEY codex review --commit HEAD
  # 期望: PASS / P0 fix 之外无新 P2/P3
  # 如果有 P2/P3: 修 + 重跑 review → clean PASS 才 commit
  ```

### Anti-Patterns added 2026-06-19 (manual_multi_round dispatch + Codex 401 root-cause)

- **Codex CLI env pollution (`CODEX_API_KEY` sentinel misroutes to OpenAI Responses API).** When `CODEX_API_KEY=*** (or any non-empty value) is present in the shell environment, Codex CLI 0.141+ picks the OpenAI Responses API key auth branch and calls `api.openai.com/v1/responses`, returning `401 Unauthorized: Incorrect API key provided: codex-ap****rver`. The local ChatGPT OAuth token is ignored. Diagnosis: `env -u CODEX_API_KEY codex doctor` will show `auth configured, websocket connected` while the polluted env shows the sentinel key error. **Fix in `scripts/codex_review_gate.sh`**: wrap the `codex review` invocation with `env -u CODEX_API_KEY` so Codex CLI falls back to ChatGPT OAuth. Do NOT delete `CODEX_API_KEY` from `.env` — it is a deliberate sentinel and removing it breaks unrelated tools.
- **27B misreads review_gate error types.** 27B frequently reports "Codex HTTP 401" when the actual output is `fail: no uncommitted changes to review` (fail-closed) or `codex exited with code N`. Always read the full `review_output.txt` in `~/.hermes/reports/review/<timestamp>/` and the codex_review_gate.sh stderr verbatim before trusting 27B's "401" framing. Distinguish: HTTP 401 = auth; "no uncommitted changes" = fail-closed because commit landed already; "exit code N" = something else.
- **Manual_multi_round trace namespace collides with daily_cron.** Both write to `~/.hermes/reports/agent_artifacts/<date>/trace_<NN>.json`. If daily_cron already wrote `trace_01.json`/`trace_02.json`, manual run cannot reuse those numbers — overwriting is a hard governance violation. **Preflight**: before writing any manual trace, run `ls ~/.hermes/reports/agent_artifacts/<date>/` and if `trace_*.json` exist, archive them to a sub-directory (e.g. `daily_cron_HHMMSS/`) before manual run writes its own `trace_01..05`. Document the archive move in `brief.md`.
- **Brief file `***` placeholder truncation.** When writing dispatch briefs to `/tmp/*.md`, do NOT use `***` (or other markdown-significant triples like `___`, `<<<`, `>>>`) as token placeholders inside shell commands. Markdown renderers (including the brief reviewer) interpret `***` as bold-italic start/end and truncate the rest of the line. Use `XXX`, `<TOKEN>`, or `__KEY_VAR__` instead. Verified 2026-06-19: writing `Bearer *** \\` in a sed command silently became `Bearer` followed by a continuation marker, breaking the script.
- **GLM-5.2 misreads bash heredoc-in-$(...) diffs.** When changing `$(cat <<EOF ... EOF)` patterns or any heredoc-in-command-substitution, GLM-5.2 may return FAIL on the review diff, claiming the diff breaks bash syntax or quotes. In the 2026-06-19 review_gate incident, the actual root cause was 3 spurious `)` on heredoc opener lines (preventing the heredoc body from being executed), and the fix was to *remove* those parens — but GLM-5.2 then flagged the removal as "breaks bash syntax" when `bash -n` passed and the same fix is what made GLM-5.2 return HTTP 200 in the first place. **Always take Codex (GPT-5.5) second opinion for shell heredoc changes**, and verify with `bash -n` before trusting either review. See `references/glm-5.2-heredoc-blindspot.md
- `manual-multi-round-boundaries.md` — N≥5 round cap, context-compaction warning, anti-pattern detection (2026-06-19 incident)` for full incident details, detection signals, and mitigation.
- **27B auto-committing without review_gate PASS** — When the review_gate fails (GLM 422 / Codex 401 / env pollution), 27B MUST NOT attempt `git commit` to unblock itself. This is a governance violation. The run must be PAUSED, escalated to 朱雀, or downgraded to a clearly-labeled reduced-review path. Round 01 of 2026-06-19 manual_multi_round is the LAST allowed exception (accepted because test-only + post-hoc GLM review clean). All future rounds MUST wait for gate.

### Pitfall AE-9：dispatcher BRIEF_PROMPT 让 qingshe `source dispatcher.sh` = 递归隐患（commit 37c27606 引入）

- **坑**：dispatcher 在 BRIEF_PROMPT 写 `source scripts/cron/no_agent/auto_evolution_dispatcher.sh && next_trace_number "$BRIEF_DIR"` 让 qingshe 获取 trace helper。但 dispatcher.sh **没有 main guard**（如 `if [[ "${BASH_SOURCE[0]}" == "$0" ]]`），`source` 会执行整个 main path 而不仅是函数定义。若 qingshe 严格遵循 prompt，会触发 dispatcher → qingshe → dispatcher 递归。
- **症状**（实测可触发）：第二个 `auto_evolution_*.start` marker 出现；qingshe 因 source 后控制流乱掉 hang/异常退出；trace_*.json 写入歧义。
- **修法（4 选 1）**：
    1. dispatcher 预分配 `TRACE_NUM=$(next_trace_number "$BRIEF_DIR")` 并 export → BRIEF_PROMPT 改为 "Dispatcher has preallocated TRACE_NUM=${TRACE_NUM}; write trace_${TRACE_NUM}.json directly. DO NOT source auto_evolution_dispatcher.sh."
    2. helper 函数移到独立 `_lib.sh`（无 main）→ qingshe 只 source 这个
    3. dispatcher.sh 加 main guard：`if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then main "$@"; fi`
    4. dispatcher 改用 pipe/heredoc 把 TRACE_NUM 传给 qingshe stdin，**不**让 qingshe 执行 dispatcher 任何部分
- **检测命令**（派工前必跑）：`grep -rn 'source.*auto_evolution_dispatcher' skills/ scripts/cron/no_agent/` → 应为空
- **反例信号**：dispatcher BRIEF_PROMPT 含 `source.*dispatcher` 指令而无 main guard
- **实战案例**：commit `37c27606` (2026-06-19) 引入 + commit `31b3220c` (2026-06-20) 移除

## 时效铁律与新 Pitfalls（2026-06-20 实战）

### 时效铁律（主公 2026-06-20 固化）
**派工后立即 review+commit**：subagent 回执 1 turn 内跑 review_gate + auto-commit + trace+wiki，**不堆**。27B/青龙/朱雀 跑完产物堆 working tree = governance violation。
- **实施**：subagent 退出 → 大象立即 `CODEX_REVIEW_PATHS=<allowed> CODEX_REVIEW_AUTO_COMMIT_PATHS=<allowed> bash scripts/review_gate.sh --uncommitted` → PASS → auto-commit → trace+wiki
- **反例信号**：subagent 回执后大象报"派了 X，等下项" → X 已完成 review+commit 才报下一步，不应 wait

### Preflight: hermes version 检查（2026-06-20 实战）
派工前必跑 `hermes --version` + 对比上游；hermes 升级（0.16 → 0.17）会 kill 在跑派工进程，导致回执前 commit 丢失。
- **实施**：派工前看 `~/.hermes/state.db` mtime + `git log --oneline -1` 对比；如 30 min 内 hermes 版本变 → 暂停派工，等下个 session
- **实战**：2026-06-20 09:13 E3 commit `31b3220c` 后主公升级 hermes 0.17 → PID 36608 派工进程死 → E3 重派时 working tree 139 M 残留（含 hermes 0.17 自带 untracked + M）

### Pitfall AE-9: marker-only SIGKILL false-positive（2026-06-20 E3 实战）
`scripts/cron/no_agent/auto_evolution_dispatcher.sh` line `: > "$RUN_MARKER"` 设计上就是创建 0 字节文件；**0 字节 .start marker ≠ SIGKILL 充分证据**。
- **症状**：dispatcher 启动后无 trace/wiki 输出 + fallback playbook 报 SIGKILL
- **反例**：launchd log 04:55-05:15 时间窗内 hermes/qingshe 无 SIGKILL；Python PID 18035 启动后 29 min 仍活 = qingshe 实际跑通
- **家族分类**：不是家族 A/B/jettison，是**其他 / marker-only false-positive + observability gap**
- **修法**：
  1. dispatcher 加 `STATUS_FILE="${BRIEF_DIR}/${RUN_ID}.status.json"` + `write_status()` helper（runtime artifact，不 commit）
  2. 8 阶段写入：marker_created / prewarm_start / prewarm_ok / prewarm_failed / qingshe_spawned / qingshe_wait_done / final_success / final_blocked / final_no_change
  3. fallback gate 加硬规则：必须满足以下任一才 fallback：
     - cron output `rc -9/137`
     - launchd hermes/qingshe `exited due to SIGKILL`
     - status.json phase 超阈值无变化 + qpid 不存在 + trace/commit 无增长
     - QINGSHE_TIMEOUT + 60s 仍无 final status
  4. 同步更新 `references/dispatcher-fallback-manual-delegate.md` 加"禁止 marker-only 判 SIGKILL"硬规则
- **实战**：E3 commit `31b3220c`（朱雀 ROOT_CAUSE_FOUND + 青龙落地）
- **完整方案**：`~/.hermes/skills/rainevo/memory/macwiki/ai/朱雀研究/2026-06-20-E3-dispatcher-sigkill.md`（15848 字节）

### Pitfall AE-10: 27B 越界 commit（2026-06-20 E1 实战）
27B 跑 manual_single 时，若 working tree 有 pre-existing M（hermes 0.17 update 残留等），27B 默认 stage 全部 M → commit 含 brief 范围外改动 = governance violation。
- **症状**：commit 含 +200 ~+300 行额外改动（如 hermes 0.17 自带的 SKILL.md version bump + Brief 模板段）
- **根因**：27B 没遵守 §Pitfall "Judging 27B scope from `git status`" 规则；commit 时把 working tree M 全部 stage
- **修法**：brief 显式强化（**已加到 patch_loop brief 模板**）：
  ```
  ## 边界（防 27B 越界 commit）
  - `git diff --cached --stat` 必须只看 allowed_files
  - commit 前验证：`git show --stat` 应 = `git diff --cached --stat` = allowed_files 列表
  - 不允许 stage 任何 working tree 其他 M（含 hermes 0.17 update 残留的 SKILL.md version bump 等）
  - 改 working tree 已有 ~20~139 M（hermes 0.17 update 残留），但 commit 只 stage allowed_files
  ```
- **实战**：E1 commit `ef99ef16` 含 routing-brain SKILL.md +316 -3（Brief Guard ~35 行 + hermes 0.17 v1.16 ~282 行）= 主公选 A 接受（v1.16 已 commit 净收益）
- **2 件套验证硬要求**：commit 后立即 `git show --stat HEAD` 验证只动 allowed_files；如发现越界 → 报主公决策（A 接受 / B' reset 拆 hunk / D amend message / E amend fixup）
- **不变量**：B' 路线需大象 `git reset --soft HEAD^` 拆 hunk → 红线 7 边界，需主公明示授权

### Pitfall AE-11: bash source 无 main guard（2026-06-20 E3 实战）
prompt 要求 qingshe `source scripts/cron/no_agent/auto_evolution_dispatcher.sh && next_trace_number "$BRIEF_DIR"` → bash source 无 main guard 会执行全脚本 main path → 确定性递归。
- **症状**：qingshe 严格遵循 prompt 时会触发递归 dispatcher/qingshe（虽然 2026-06-20 没真触发，但下次必爆）
- **根因**：37c27606 commit 新增的 prompt 片段要求 qingshe source dispatcher
- **修法**：
  - 删除 `source scripts/cron/no_agent/auto_evolution_dispatcher.sh && next_trace_number ...` 字样
  - 改用 dispatcher 预分配的 `TRACE_NUM=${TRACE_NUM}`，prompt 明确写 "Dispatcher has preallocated TRACE_NUM"
  - prompt 显式写 "Do NOT source auto_evolution_dispatcher.sh"
- **实战**：E3 commit `31b3220c` 删除 unsafe source + 加 TRACE_NUM 预分配段

## Pitfalls (实战 2026-06-20 dispatcher SIGKILL 根因复盘 + 6 commits 落地)

### AE-9：27B mixed commit 含 pre-existing working tree M（commit 越界复发）

**坑**：派工 brief 不显式说明 working tree M（hermes 升级残留 / 第三方工具残留），27B 跑 `git add -A` / `git add .` 时把 pre-existing M 全部 stage + commit，污染 brief 范围外的文件。commit hash N 含的 file count 远超 brief allowed_files；commit message 只描述 brief 任务，但实际 diff 含无关改动。

**症状对**（2026-06-20 E1 ef99ef16 实战）：
- 派 E1 brief 让 27B 改 `skills/devops/hermes-routing-brain/SKILL.md` 加 §Brief Guard 段
- commit ef99ef16 实际含 +316 -3 改动（净增 +316 行）vs brief 预期 ~35 行
- 含 hermes 0.17 update 残留（v1.14.0 → v1.16.0 + 新增"派工 Brief 模板"段 ~282 行）
- commit message `add brief guard for N>=5 manual_multi_round` 只描述 Brief Guard，**未提 v1.16 update**

**根因**：auto-evolution §Pitfall AE-5 强调 "Use `git diff --cached --stat` (which only shows the staged portion of 27B's actual commit candidate)"——但 E1 27B 用 `git add -A` 把全部 M 一起 stage，**没**遵守 AE-5 的 `git diff --cached` 判 scope 原则。

**修法——brief 模板防御段**（**新派工 brief 必加**）：
1. **显式列 working tree M 数**（如 `working tree 已有 ~20 M (hermes 0.17 update 残留)`）
2. **显式禁 `git add -A` / `git add .`**——只用 `git add <allowed_files>` 或 `git add -u <tracked>`
3. **显式要求 2 件套 path 抽查**——`git show --stat HEAD` 确认只动 allowed_files + working tree M 数不变
4. **commit message 准确性**——message 应包含 working tree 残留（如有）的来源说明（如 `+ hermes 0.17 update v1.16 routing-brain`）

**不修后果**：commit message 与实际 diff 不一致；git history 混合不同性质改动；git bisect / rebase 难；后续 amend message 需主公明示授权大象 amend。

**反例信号**（命中其一就是踩坑）：
- 27B commit `git show --stat HEAD` 显示文件数 > brief allowed_files 数
- working tree 残留 M 在 commit 后消失 = pre-existing 被 commit
- commit message 与 git show 实际 diff 描述不符

**实战案例**：2026-06-20 E1 commit ef99ef16（routing-brain SKILL.md +316 行 = 35 行 Brief Guard + 281 行 v1.16 update 残留）；主公选 A 接受（commit 留，message 不完美但功能正确）。后续 O2 cd11b4af / O1 21c78505 27B 守规矩只 stage allowed_files = AE-9 防御有效。

---

### AE-10：派工后立即 review+commit 时效铁律（主公 2026-06-20 固化）

**铁律**：subagent（27B / 青龙 / 朱雀 / 青蛇 / 白虎）回执后，**1 turn 内**必须跑完以下 4 步：
1. 读 stdout + commit hash 解析
2. `git show --stat <commit_hash>` 验证只动 allowed_files（2 件套 path 抽查）
3. 跑 `CODEX_REVIEW_PATHS=<allowed_files> bash scripts/review_gate.sh --uncommitted` (defensive double check)
4. 立即派下一项 subagent（不 idle 等）

**不堆** = governance violation（主公 2026-06-20 指令）：
- 27B / 青龙 / 朱雀 跑完产物堆在 working tree = 不允许
- 派工链 N 项串行时，每项 subagent 回执 → 1 turn 内 review_gate + auto-commit + trace + wiki
- "等等再 commit" = 错；"先派下一项再补 commit" = 错

**实测**（2026-06-20 6 commits 落地）：
- E3 31b3220c → E9 2ff0f531 → E1 ef99ef16 → O2 cd11b4af → O1 21c78505 → hermes 0.17 2602e31d
- 6 commits 平均 <2 min review+commit 延迟
- 无 commit 堆压（每项回执立即收口）

**修法**——大象派工后**绝不**做：
- ❌ 静默等下一个通知（应该 1 turn 内立即 review+commit）
- ❌ "先看看其他事再回来 commit"（应该立即）
- ❌ "等主公确认再 commit"（除非主公 pivot 信号说要等）
- ❌ 把 review_gate 拖到下个 turn（应该当 turn 跑）

**反例信号**（命中其一就是踩坑）：
- subagent 回执后超过 1 turn 还没跑 review_gate
- working tree 有上一轮 subagent 的未 commit 改动
- git log 显示有 subagent 跑过但没 commit

**与已有 Pitfall 对比**：
- §"Patch Loop step 0 MANDATORY preflight" — **派工前**门禁（review_gate functional check）
- AE-10 — **派工后**门禁（subagent 回执 1 turn 内收口）
- §"Source Gate Scope" — commit 时 CODEX_REVIEW_PATHS 限定
- 3 段互补：preflight（派工前） → 派工中（subagent 跑） → 收口（AE-10 派工后）

---

### AE-11: 派工命令 cd 路径必须与 brief **逐字符**一致（2026-06-20 Ollama embedding 派工实战）

**坑**：大象 write_file brief 时按 `/Users/loyuran/.hermes` 双 n 路径写；但派工 terminal command `cd /Users/loyuran/.hermes` 打**单 n**（手误）→ bash `cd` 失败 → exit 1 → background process 立即退，**无 commit 风险但浪费 1 turn + 主公状态报告错位**。

**症状对**：
- `bash: cd: /Users/loyuran/.hermes: No such file or directory`
- background process exit code 1（**不**是 SIGKILL 137/143）
- process log 头几行是 cd 失败（**不**是 27B 启动）
- 无 trace_*.json / 无 wiki record / 无 commit

**反例 vs 真正 SIGKILL**：
- cd 路径错 → exit 1，立即退，无产物
- SIGKILL → exit 137（128 + 9），有部分产物（如 trace_01.json 但无 commit）

**修法——大象派工命令模板强制 `$HOME`**（消除手误）：
```bash
# 反例（手误单 n）：
cd /Users/loyuran/.hermes && hermes --profile X chat -q "$(cat /tmp/brief.md)" --yolo

# 推荐（用 $HOME 或与 brief 完全一致）：
cd "$HOME/.hermes" && hermes --profile X chat -q "$(cat /tmp/brief.md)" --yolo
# 或绝对路径：
cd /Users/loyuran/.hermes && ...
```

**预防**（**派工前 5 秒检查**）：
```bash
pwd   # 当前 cwd
ls "$HOME/.hermes" 2>&1 | head -2  # 验证 HOME/.hermes 存在
# brief 中的 `<cd path>` 与 派工 command 中的 `cd <path>` 必须**逐字符**一致
```

**反例信号**（命中其一就是踩坑）：
- 派工命令 exit 1 + 输出 `bash: cd: ...: No such file or directory`
- background process log 头几行是 cd 失败
- 无 trace / 无 wiki record
- 主公系统提示 `Bash exited with code 1` 而**不**是 137/143

**实战案例**：2026-06-20 12:54 派 2 M 残留 commit → brief 写双 n → 派工命令打单 n → bash 失败 → 立即 SIGTERM + 重派（cd 路径修双 n）→ commit a014db00 落地。

**教训**：大象派工命令的 cd 路径必须**逐字符**与 brief 中的 `<cd path>` 一致；用 `$HOME/.hermes` 变量或自动 `pwd` 检测消除手误。

---

### AE-12: brief `no_commit_reason` 必须**严格**明确——tracked file 改动 = 必须 commit（2026-06-20 Ollama embedding 派工实战）

**坑**：大象写青龙 Ollama embedding brief 时，在 `no_commit_reason` 段写 "This is local service/config/launchd state remediation, not repo source change. Do not commit."——主公质疑"青龙为何不 commit？review 没通过吗？"——大象**误判**了 config.yaml 改 base_url 和 7 plist 删除都是**非 source 改动**。

**症状对**：
- 主公问"青龙为何不 commit？review 没通过吗"
- brief `no_commit_reason` 段理由含糊（如 "local service config remediation" / "infra state" / "config only"）
- 27B 按 brief 不 commit → **违反主公 2026-06-20 固化新规"派工后立即 review+commit"**

**反例**（错误判断"no commit"边界）：
- ❌ "config 改动不 commit"（**错**——tracked file in git 必须 commit）
- ❌ "launchd plist 删除不 commit"（**错**——tracked file 删除必须 commit）
- ❌ "local service remediation 不 commit"（**错**——只要改了 tracked file 就必须 commit）

**正确判断**（"no commit" 真的边界）：
1. 改动范围仅在 .gitignore 拒绝的路径（如 `reports/agent_artifacts/` runtime / `wiki/memory/`）
2. 改动范围仅在 Ollama local model store（如 `~/.ollama/models/`——不是 git repo）
3. 改动范围仅在 daemon 状态（如 `~/.ollama/` runtime state）
4. 改动范围仅在 hermes runtime state（如 `~/.hermes/state/` / `~/.hermes/sessions/`——在 .gitignore）
5. 改动全部是**运行时副作用**（如 ollama serve 启动 — **不**改文件）

**修法——brief `commit_required` 段模板**（**派 tracked file 改动 brief 必加**）：
```markdown
commit_required: yes
- **必须 commit source 改动**（按主公 2026-06-20 固化新规"派工后立即 review+commit"）：
  - 1 commit 包含 N 类改动（list 出每个 allowed_file 改什么）
  - commit message: <type>(scope): <subject>
  - CODEX_REVIEW_PATHS 限定为 <allowed_files 列表>
  - CODEX_REVIEW_AUTO_COMMIT_PATHS 与上同
  - 跑 scripts/review_gate.sh 后 PASS → auto commit
  - 2 件套 path 抽查：git show --stat HEAD 确认只动 allowed_files
- **不** commit runtime artifacts（reports/agent_artifacts/ 等）
- **不** commit 27B / gbrain.mcp plist（forbidden）
no_commit_reason:
- 只在 review_gate FAIL / allowed_files 之外有冲突 / 任务真未完成时**不** commit；否则必须 commit
```

**反例信号**（命中其一就是踩坑）：
- brief `no_commit_reason` 段写"local service config remediation" / "infra state" / "config only" 等含糊理由
- 改的内容包含 tracked file（如 config.yaml / SKILL.md / *.plist）但 brief 说"do not commit"
- 主公质疑"为什么 X 不 commit" → 大象应立即识别 brief 错误，重派

**实战案例**：2026-06-20 Ollama embedding → 大象第一次 brief `no_commit_reason: This is local service/config/launchd state remediation, not repo source change. Do not commit.` → 主公问"青龙为何不 commit" → 大象识别错误 → SIGTERM + 改 brief 加 `commit_required: yes` → 重派 → commit `95792fef` 落地（8 files +2 -280）。

**教训**：**tracked file 改动 = 必须 commit**。"config 改动" / "launchd 改动" 都不是 no_commit 的合理理由——都是 git tracked source 改动。大象写 brief 时**严格**区分 tracked vs runtime（runtime = reports/ / state/ / sessions/ / wiki/memory/）。

---

### AE-13: 派工前**必**先 write_file brief 再 cat 引用——空 brief 事故防御（2026-06-20 白虎审查派工实战）

**坑**：大象派工 terminal command `hermes --profile X chat -q "$(cat /tmp/<brief>.md)" --yolo` 时，**未先 write_file** `/tmp/<brief>.md` → `cat` 失败（文件不存在）→ bash `$(...)` 扩展为空字符串 → hermes 收到空 brief → 27B 启动 chat session 立即退（无任务，"Goodbye!"）→ process `already_exited, exit_code=0`。

**症状对**：
- process 启动后 exit 0（**不**是 1）—— 27B 收到空 brief 后正常退出
- process log 显示 "Welcome to Hermes Agent!" + `baihu ❯` + "Goodbye!" 模板（无任务）
- **无** trace_*.json / **无** wiki record / **无** commit
- `ls /tmp/<brief>.md` → No such file or directory

**反例 vs 派工成功**：
- 派工成功：process uptime > 30s + log 显示 `📋 plan update N/N ✓` + `commit hash: abc123`
- 空 brief 失败：process uptime < 5s + log 显示 "Welcome" → "Goodbye!" + exit 0

**根因**：大象派工命令模板写错（**未**先 write_file）——**只**写了派工 terminal command，没分两步。

**修法——派工命令模板强制 2 步**：
```bash
# Step 1: write_file brief（always first）
write_file(path="/tmp/<brief>.md", content="<brief>")

# Step 2: 派工 terminal command（after write_file confirmed）
terminal(background=true, command='cd "$HOME/.hermes" && hermes --profile X chat -q "$(cat /tmp/<brief>.md)" --yolo', notify_on_complete=true)
```

**预防**（**派工前 5 秒检查**）：
```bash
test -f /tmp/<brief>.md && echo "OK brief exists" || echo "MISSING brief — write_file first!"
```

**反例信号**（命中其一就是踩坑）：
- process log 显示 "Welcome" + "Goodbye!" 模板（< 5s uptime）
- `ls /tmp/<brief>.md` 失败
- main 看到自己派工 command 没先 write_file
- background process exit 0 + 无产物 + 无 commit

**实战案例**：2026-06-20 白虎审查 7 commits → 大象派工命令 `cat /tmp/baihu_audit_7_commits_brief.md` 但 brief **未 write_file** → 空 brief → 27B 退 → 延迟通知"空 brief 进程已退" → write_file 正确 brief + 重派 → 白虎审查报告落地。

**教训**：大象派工 terminal command **强制 2 步**：(1) write_file brief 到 `/tmp/<brief>.md`，(2) 派工 terminal command cat 引用。**不**写 step 1 = 必然空 brief 事故。

---

### AE-14: Crystallize `--conclusions` 最多 5 条原子结论（cli 限制，2026-06-20 收口实战）

**坑**：大象跑 `python3 -m skills.rainevo.cli crystallize --conclusions "<6 条 semicolon 分隔>"` 时，超出 5 条限制 → cli 报错 `{"ok": false, "error": "--conclusions 最多允许 5 条原子结论"}` → atoms **未**入 pending queue → 任务未真正 Crystallize 闭环。

**症状对**：
- cli 输出 `{"ok": false, "error": "--conclusions 最多允许 5 条原子结论"}`
- `atoms_added: 0`（**没**真入 queue）
- main 误以为 Crystallize 成功，实际 pending_fusion_write.jsonl 没新增

**根因**：cli `--conclusions` 解析 semicolon 分隔字符串成原子结论，超 5 条 → fail-closed。

**修法——Crystallize conclusions 严格 5 条以内**：
```python
# 反例（7 条超出）：
--conclusions "9 commits落地;2M残留;Ollama替代18088 dim=1536 PASS;新规派工后立即review+commit;剩余profiles/baihu 27 untracked;profiles/baihu/config.yaml M;hermes-cron-health-watcher SKILL.md M"

# 推荐（5 条精简 atom，每条 <120 字符）：
--conclusions "9 commits全部落地;2M残留a014db00含Pitfall 30 dispatcher SIGKILL+AE-9 mixed commit;Ollama替代18088 dim=1536 PASS(27B主动发现brief漏列的~/.gbrain/config.json);新规派工后立即review+commit全程验证;剩余profiles/baihu 27 untracked per .gitignore设计"
```

**5 条组织模板**（按 hermes-cron-ops §Crystallize 规则）：
1. **核心 commit / 落地状态**（如"9 commits 全部落地"）
2. **关键 pitfall / 教训**（如"2M 残留 commit 含 dispatcher SIGKILL + mixed commit"）
3. **技术发现**（如"Ollama 替代 18088 dim=1536 PASS"）
4. **流程 / 治理教训**（如"新规派工后立即 review+commit"）
5. **剩余风险 / 待处理**（如"profiles/baihu 27 untracked per .gitignore 设计"）

**预防**（**跑 Crystallize 前数 semicolon**）：
```bash
conclusions="<brief>"
n=$(echo "$conclusions" | grep -o ";" | wc -l)
[[ $n -le 4 ]] && echo "OK ≤ 5 atom conclusions" || echo "EXCEED $((n+1)) > 5 — trim!"
```

**反例信号**：
- cli 输出 `{"ok": false, "error": "--conclusions 最多允许 5 条原子结论"}`
- `atoms_added: 0` 但 exit 0
- pending_fusion_write.jsonl mtime 没更新
- 多次 Crystallize 重复跑 → 同 content 排队

**实战案例**：2026-06-20 Ollama embedding 收口 → 大象第一次写 7 条 conclusions → cli 报错 → 改 5 条精简 atom → atoms_added=5 → pending queue 入。

**教训**：Crystallize `--conclusions` **最多 5 条**（semicolon 分隔）；主公凝练时**严格**按 5 段模板（commit / pitfall / 技术 / 流程 / 风险），每条 <120 字符。

---

### AE-16: 27B 主动 add brief 外文件做"根因 fix" — AE-5 应用实例（2026-06-24 batch1a 实战）

**坑**：派 brief 限定 13 文件 4 commit，subagent 在跑 commit 1.4 (5e9de029) 之后**主动** add `scripts/rainevo_reading/finance_manifest.py`（不在 allowed_files 列表）做 "COMPILED_DIR 三层 fallback 修复 0-entry 覆盖风险" fix，commit `696f2a0b`。

**判定（按 AE-5）**：
- 改动**跨出** commit 1.4 allowed_files 字面（finance_manifest.py 没列）
- 但 finance_manifest.py 与 commit 1.4 主题**根因相关**（同一目录 rainevo_reading，与 finance_industry_sweep.py 同型路径解析）
- fix 是**根因 fix 优于症状 fix**（避免 0-entry 误覆盖数据）
- **接受 + wiki record 标注"超 brief 字面但 fix 根因"**

**brief 必加段（避免 27B 主观判断）**：
```markdown
## 根因 fix 边界（AE-5 应用）
- 允许 fix 范围：与 commit 主题同一目录 / 同一函数 / 同一 config pin
- 不允许 fix 范围：跨模块、跨语言、跨 owner
- 改 allowed_files 外的文件 = 必须在 wiki record 标注"超 brief 字面"
- 同一模块的"顺手 fix"应拆独立 commit（不混入原 commit）
```

**反例信号**（27B 主观判断 fix 边界）：
- commit message 与 diff 描述不一致
- `git show --stat` 显示文件数 > brief allowed_files
- working tree 残留 M 在 commit 后消失 = pre-existing 被 commit

**实战案例**：2026-06-24 batch1a commit 696f2a0b（finance_manifest.py COMPILED_DIR 三层 fallback，主公按 AE-5 流程接受）

### AE-17: 派工 brief 必含"working tree 必查"段（git status preflight，2026-06-24 实战）

**坑**：派工前 working tree 已有 17 M + 3 untracked。**subagent 看到这些 M 容易困惑**：
- 哪些是 brief 范围内（必须 stage）？
- 哪些是 brief 范围外（保留 working tree 等下个任务）？
- 哪些 M 是 subagent 自己改的（要 commit）？

**修法——派工 brief 必加 4 段**：
```markdown
## Working Tree Preflight（必填）
1. `cd $HOME/.hermes && git status --short` → 列出所有 M + D + untracked
2. **按主题分组** M：每个 commit 一个主题
3. **明确 allowed_files** 列表 per commit
4. **明确禁 stage** 列表

## 2 件套 path 抽查（必填，AE-9 防御）
- `git diff --cached --stat` → 只看 staged 区域
- `git show --stat HEAD --name-only` → 改后验证
```

**反例信号**：
- 派工 brief 没 working tree 段 → 27B 主观判断
- 派工 brief 只列"commit N" 没说 allowed_files → 27B `git add -A`
- 派工 brief 没禁 stage 列表 → 27B 把 working tree 残留一起 commit

### AE-18: image-vlm style archive 风险（2026-06-24 batch1a interrupt 实战）

**坑**：working tree 已有 staged R `skills/image-vlm/* → skills/.archive/image-vlm/image-vlm/*`。subagent 决定**不** archive 但**没** revert R 也没 `git rm` source —— archive 副本仍在 disk 但 git 没追踪。最终被 subagent 后续 commit 62eb243e 用 `git mv` rename 落地。

**症状对**：
- `git status` 显示 `D skills/image-vlm/*`（unstaged delete）+ archive `untracked`
- 4 个 file 内容 diff 验证：archive 副本 = 原 tracked content（一致）
- 如果直接 commit D（不 add archive）→ **image-vlm 在 git history 中丢失**

**修法——2 选 1**：
1. **若要 archive**：`git mv skills/image-vlm/* skills/.archive/image-vlm/image-vlm/` → 1 commit (rename)
2. **若要彻底删**：`git rm` + `rm -rf archive` + commit D —— **确认 disk 备份后再删**

**派工 brief 必加段（archive 任务）**：
```markdown
## Archive 处理（禁 source rm 不 add archive）
- 方式 A：`git mv source/* archive/dst/` + 1 commit (rename)
- 方式 B：`rm -rf source/* archive/dst/*` + commit D
- 方式 C（危险）：`rm source/*` 但 archive untracked → **禁止**
```

### AE-19: 27B 跑 final verification 时被 interrupt → wiki record + crystallize 没收口（2026-06-24 batch1a 实战）

**坑**：subagent 跑完 4-5 commit + trace_NN.json + final verification 步骤时，被 interrupt 打断。**subagent 写 wiki record + 跑 crystallize 通常在最后 verification 之后**，interrupt 后 wiki record 仍 fallback run 版本，crystallize 队列空。

**修法——3 选 1**：
1. **subagent 跑前**：brief 必加段 `wiki record + crystallize 5 条原子结论` 是**必填**的 step 5，不放最后
2. **subagent 跑中**：每个 commit 后立即写 wiki stub
3. **大象收口**：interrupt 后大象 1 turn 内手动 append wiki record + 跑 crystallize（per AE-10 时效铁律），**不**等下个 session

**大象收口模板**（interrupt 后）：
```bash
# 1. 写 wiki record
cat >> "$HOME/.hermes/skills/rainevo/memory/macwiki/ai/自动进化/<date>.md" <<WIKI_EOF
## Run <date> via 大象 manual_multi_round — <task> (interrupted)
...
WIKI_EOF

# 2. 跑 crystallize（per AE-14 5 条限制）
python3 -m skills.rainevo.cli crystallize --conclusions "<5 atom>"
```

**实战案例**：2026-06-24 batch1a interrupt 在 final verification V3 grep + V4 Ollama 27B 步骤，5 commit + trace_01-04 落地，wiki record + crystallize 未跑（待大象收口）。批 1b commit 62eb243e 由 subagent 在 interrupt 后继续完成（16 文件 mixed commit, 大象按 AE-5 接受 + 标注"超 brief 字面但 fix 根因"）。

### AE-20: 大象自身 rules/AGENTS/SOUL/skills 元规则变更按 gates.md §Commit 收口（2026-06-24 实战）

**坑**：批 1b commit 62eb243e 包含 `rules/routing.md` + `profiles/baihu/config.yaml` 元规则变更，但**由 subagent 而非大象自己 commit**。按 gates.md §Commit line 101 "大象不提交业务改动；仅在自身 rules/AGENTS/SOUL/skills 元规则变更且门禁通过时可收口提交" —— **元规则变更由大象收口**。

**判定（AE-20）**：
- 62eb243e commit 内容**正确**（rules/routing.md + profiles/baihu/config.yaml 同步 27B 后端到 Ollama 11434，**合理变更**）
- 但 subagent 越权替大象 commit 元规则
- **接受 commit 内容** + **wiki record 标注**"subagent 主动 commit 元规则 by gates.md §Commit line 101 — 大象默认接受"

**修法——大象派工 brief 必加段（涉及元规则变更时）**：
```markdown
## 元规则边界（gates.md §Commit 应用）
- rules/*.md / AGENTS.md / SOUL.md / profiles/*/config.yaml / skills/<元规则>/SKILL.md 由大象自己收口
- brief 列 allowed_files 时**不**含元规则（除非显式授权 subagent）
- subagent commit 含元规则 = 大象收到回执 1 turn 内 review + 标注 "subagent 越权但接受" 或 revert
```

**实战案例**：2026-06-24 批 1b commit 62eb243e（subagent 主动 commit rules/routing.md + profiles/baihu/config.yaml 元规则；大象按 gates.md §Commit 接受 + wiki record 标注）

---

### AE-21: qwen27b thinking/reasoning → baihu dispatcher "No reply: empty content"（2026-06-27 实战）

**坑**：qwen27b（以及所有基于 qwen35 架构的 27B MTP 模型）的 GGUF 内置 `thinking` capability。Ollama 0.30.9 自动检测 `` 标签，把模型输出提取到 API 响应的 `reasoning` 字段，`content` 字段为空字符串。Hermes 客户端读 `content` 看到空 → 报 `"No reply: the model returned empty content after retries and any fallback providers"` → 触发 fallback 链。

**症状对**（命中 3 个即可确认）：
1. Hermes CLI 报 `⚠️ No reply: the model returned empty content after retries and any fallback providers`
2. 直接 curl Ollama API 看到 `"content": ""` 且 `"reasoning": "Here's a thinking process..."`（或类似思考文本）
3. `ollama show <model>` 显示 `Capabilities: thinking`
4. 即使改 Modelfile 加 `PARAMETER enable_reasoning false` 也会报 `unknown parameter`（Ollama 0.30.9 不支持）
5. 用 `raw` 模式（`/api/generate` + `"raw": true`）能拿到完整的带 `` 标签的原始输出

**根因**：
- qwen35 架构的 GGUF 在 metadata 中声明了 `thinking` capability（不可通过 Modelfile 覆盖）
- Ollama 0.30+ 尊重 GGUF metadata 的 `thinking` 标志，自动提取 `` 内容到 `reasoning` 字段
- 同一 GGUF blob 的不同 Modelfile 变体（`qwen27b:latest` / `qwen27b-test-nothink:latest` / `hermes-baihu-qwen36-27b-mtp:latest`）**全部共享此行为**——它们都用同一份 GGUF（sha256-4825c...）
- 此模型改为 `no-think` 方式运行只能在下游 Hermes 层处理，Ollama 层面无参数开关

**修法——baihu profile 模型优先级修正**：
- **不要**让 qwen27b 作为任何 profile 的 `default` 模型。Hermes 客户端每次调用先走 default，default 返回空 content 后触发 fallback，增加延迟（5-10min extra）且 fallback 不可靠。
- **推荐配置**（匹配 `AGENTS.md` 白虎模型声明）：
  ```yaml
  # baihu profile
  model:
    default: deepseek-v4-flash          # 或 kimi-k2.7-code
    max_tokens: 131072
    provider: opencode-go
  fallback_model:
    provider: ollama
    model: qwen27b
    max_tokens: 32768
  ```
  default 用开箱即用的 opencode-go 云端模型（`deepseek-v4-flash` 或 `kimi-k2.7-code`），qwen27b 仅作 fallback 兜底（当地网络/API 不可达时勉强可用）。

- **不推荐**（qwen27b 作 default 的旧配置——触发了本次故障）：
  ```yaml
  model:
    default: qwen27b          # 会触发 thinking/reasoning → 空 content → 被迫 fallback
    provider: ollama
  fallback_model:
    provider: opencode-go
    model: kimi-k2.7-code
  ```

**诊断 3 步**（当 dispatcher 报 "No reply: empty content" 时）：
1. **验证 qwen27b thinking**：`curl -sf http://127.0.0.1:11434/v1/chat/completions -H "Content-Type: application/json" -d '{"model":"qwen27b","messages":[{"role":"user","content":"ping"}],"max_tokens":5}' | python3 -c "import json,sys; d=json.load(sys.stdin); print('content:', repr(d['choices'][0]['message'].get('content','')))"` → 若输出 `content: ''` 即命中
2. **检查 baihu profile 模型优先级**：`cat ~/.hermes/profiles/baihu/config.yaml | head -10` → 验证 default 不是 qwen27b
3. **检查 fallback provider 是否通畅**：`curl -sf --max-time 10 -H "Authorization: Bearer $OPEN...KEY" "https://opencode.ai/zen/go/v1/models"` → 验证 API 可达

**预防——派工 brief 段**（涉及 baihu profile 或本地模型 crontab 时必写）：
```markdown
## baihu 模型可用性前置检查
- [ ] default 模型不是 qwen27b（应至少为 opencode-go 的 deepseek-v4-flash 或 kimi-k2.7-code）
- [ ] qwen27b 仅在 fallback 位
- [ ] `opencode-go` 云 API 可达（curl opencode.ai 确认）
- [ ] qwen27b 如必须作 default → 需在 Hermes client 层增加 `reasoning`→`content` fallback（目前没有此支持）
```

**反例信号**：
- dispatcher raw log 显示 `⚠️ No reply: the model returned empty content after retries and any fallback providers`
- dispatcher `status.json` 显示 `phase: final_blocked`, `baihu_exit: 0`
- baihu config.yaml 的 `model.default: qwen27b`（或任何 Ollama 本地模型）
- 直接 `hermes --cli --yolo -z` 速度极慢（>60s 无响应）= fallback 链叠加延迟

**不修后果**：
- 每次调度 baihu/cron dispatcher，qwen27b 作为 default 返回空 content → 触发 fallback → 10-20min 额外延迟
- fallback 不可靠时（opencode-go 瞬态不可达）→ dispatcher 全失败 → cron job 整体跳过
- 累计多次失败 → cron-heal-watcher 误报 → 分流排查资源

---

### AE-22: dispatcher parse_baihu_output 未区分 HTTP 429 / 4xx → trace 误标 failure_type（2026-06-30 实战）

**坑**：当 baihu 的 default 模型（qwen27b 因 thinking bug 返回空 content）触发 fallback 到 opencode-go（deepseek-v4-flash），若 opencode-go 返回 HTTP 429 Rate Limit，`BAIHU_OUTPUT` 为 `"API call failed after 1 retries: HTTP 429: Rate limit reached for requests"`。但 `parse_baihu_output()` 未识别此模式——不匹配 DONE/BLOCKED/NO_CHANGE/Broken pipe 任意正则 → 落入 `else` 分支（unrecognized output）。同时 `check_dispatcher_evidence` 因无 trace/commit 证据返回 false → outcome = `blocked`, no_commit_reason = `"unrecognized baihu output, no execution evidence"`。

随后 `write_minimal_trace()` 硬编码 `"failure_type": "model_empty_content"` —— **完全错误**。真实根因是 **HTTP 429 限速**（AE-21 qwen27b 空 content 只是触发 fallback 的诱因，非阻塞根因）。

**诊断关键**：
- 读 `RAW_LOG`（`baihu_raw.log`）而非仅看 `trace.json`——RAW_LOG 记录 `"API call failed after 1 retries: HTTP 429"`（真实错误）
- trace.json 的 `failure_type` 字段不可靠——`write_minimal_trace()` 对所有 blocked 写 `"model_empty_content"` 而非真实原因
- `baihu_exit=0`（hermes CLI 自身正常退出，不表示模型调用成功）

**症状对**（2026-06-30 实战）：
- status.json: `phase: final_blocked`, `baihu_exit: 0`, `outcome: blocked`
- trace_01.json: `failure_type: "model_empty_content"`（**误标**——实际是 429）
- baihu_raw.log: `"API call failed after 1 retries: HTTP 429: Rate limit reached for requests"`（真实根因）
- brief.md: Baihu Output 含 `API call failed after 1 retries: HTTP 429`
- **没有** `⚠️ No reply: the model returned empty content`（AE-21 特有症状——证明 qwen27b 空 content 已走 fallback，没暴露给用户）

**触发的完整失败链**：
```
baihu 启动 → hermes CLI 走 default (qwen27b) → 空 content (thinking bug)
  → hermes CLI fallback 到 opencode-go (deepseek-v4-flash) → HTTP 429
    → hermes CLI 重试 1 次后仍然 429 → 输出到 stdout
      → dispatcher parse_baihu_output → 无法识别 → outcome=blocked → trace 误标
```

**根因**：
1. **`parse_baihu_output()`（dispatcher.sh ~L308-376）缺少 HTTP 4xx 模式匹配**。函数仅匹配 DONE / DONE_WITH_CONCERNS / BLOCKED / NO_CHANGE / Broken pipe。HTTP 429/4xx 落入 unrecognized 分支。
2. **`write_minimal_trace()`（~L382-407）硬编码 `failure_type`**，不反映真实错误类型。
3. **AE-21 未执行**——profiles/baihu/config.yaml 仍以 qwen27b 为 default，2026-06-30 时仍未按 AE-21 建议修改。

**修法**：
1. **[配置层·2026-06-30 已执行]** `profiles/baihu/config.yaml` 交换 default/fallback：default = deepseek-v4-flash (opencode-go), fallback = qwen27b (ollama)。（AE-21 方案已存在，本次才落地。）
2. **[脚本改进·建议未来 dispatch]** `parse_baihu_output()` 加 HTTP 4xx/5xx 模式匹配：
   ```bash
   elif echo "$BAIHU_OUTPUT" | grep -qiE 'HTTP [45][0-9][0-9]' 2>/dev/null; then
       OUTCOME="blocked"
       NO_COMMIT_REASON="baihu API returned HTTP error: $(echo "$BAIHU_OUTPUT" | grep -oE 'HTTP [45][0-9][0-9][^\\n]*' | head -1)"
   ```
3. **[脚本改进·建议未来 dispatch]** `write_minimal_trace()` 不再硬编码 `failure_type`，改为：
   ```bash
   local fail_type="model_unrecognized"
   if echo "${NO_COMMIT_REASON:-}" | grep -qi "429\\|rate limit"; then fail_type="provider_rate_limited"
   elif echo "${NO_COMMIT_REASON:-}" | grep -qi "401\\|unauthorized"; then fail_type="provider_auth_error"
   elif echo "${NO_COMMIT_REASON:-}" | grep -qi "empty content"; then fail_type="model_empty_content"
   elif echo "${NO_COMMIT_REASON:-}" | grep -qi "unrecognized baihu output"; then fail_type="unrecognized_output"
   fi
   ```

**不接受"改 dispatcher 脚本"被 blocker**：dispatcher.sh 当前由 no_agent cron runner 直接执行，改动需走 review_gate + commit 流程（业务脚本改动）。本 pitfall 供未来 青龙/朱雀 修 dispatch 时参考。

**反例信号**（命中其一是 AE-22）：
- 读 trace_01.json 看到 `failure_type: "model_empty_content"` 但 baihu_raw.log 实际是 `HTTP 429`/`4xx`/`5xx`
- status.json `baihu_exit: 0` + `outcome: blocked` + `phase: final_blocked`
- BAIHU_OUTPUT 含 `API call failed`/`HTTP 4xx`/`rate limit` 但 classify 为 unrecognized
- brief.md 的 Baihu Output 段落开头是 API error 而非 DONE/DONE_WITH_CONCERNS/BLOCKED/NO_CHANGE

**实战案例**：2026-06-30 05:00 dispatcher 运行 → AE-21(未修复) + 429 → blocked。大象手动修复：profiles/baihu/config.yaml 交换 default/fallback → 手动 background 补跑 dispatcher。

**后续改进**：若 dispatcher 再次因 opencode-go 429 失败，应加 opencode-go 重试前等待（sleep+retry）或 baihu 派工前 `curl opencode.ai` 检查配额。

---

## 朱雀方案→自动进化候选池工作流（主公 2026-06-27 纠正）

**用户期望的工作流（主公原创指令）**：
> "朱雀研究近一周有哪些可优化和需要修复的地方，出方案，调用自动进化 skill 优化"

**含义**：朱雀完成研究后，将发现项注册为 auto-evolution 候选 → auto-evolution skill 自行拣选和执行。大象不手动拆派给各角色。

**错误做法（大象初犯）**：
1. 朱雀出方案
2. 大象逐项手动拆派给青龙/白虎/玄武 → ❌ 主公纠正
3. auto-evolution 沦为可选项

**正确做法**：
1. 朱雀出方案（含每个候选的 priority/risk/scope 等信息）
2. 大象将候选写入 pool（`/tmp/auto_evolution_candidate_pool_<date>.md` 或直接写入 skill task）
3. 大象触发 auto-evolution manual_single → baihu 从池中选最高分 target
4. auto-evolution 自行执行、验证、review_gate、commit、结晶
5. 大象仅汇总进度和触发下一轮

**何时用候选池 vs 手动派工**：

| 场景 | 走候选池 | 手动派工 |
|------|----------|----------|
| 朱雀研究产出的可优化/修复项 | ✅ | ❌ |
| 主公明确说"派青龙修X"/"让白虎审Y" | ❌ | ✅ |
| dispatch 失败需立即修复的死锁 | ❌（太慢） | ✅ |
| 单次简单任务（1-2 文件改动） | 可选 | ✅（更快） |
| **清候选池（drain-pool）**：朱雀方案产出的 N 个候选，逐轮 manual_single 串行 | ✅ 自动拣选 | ❌（效率低） |

**实施细节**：`references/candidate-pool-workflow.md`

## References

- [references/deli-autoresearch-phase1-stale-tracking.md](references/deli-autoresearch-phase1-stale-tracking.md) — Phase 1: stale_count tracking + auto-pivot in dispatcher + direction dedup query script (Deli_AutoResearch eval, 2026-07-01)
- [references/candidate-pool-workflow.md](references/candidate-pool-workflow.md) — 朱雀方案→候选池→auto-evolution 拣选执行工作流（主公 2026-06-27 纠正）
- [references/cron-false-green-hardening.md](references/cron-false-green-hardening.md) — agentTurn → no_agent wrapper conversion to eliminate model hallucination risk (P1.1 skill-regression-gate-daily, 2026-06-27)
- [references/dispatcher-empty-content-impl-2026-06-27.md](references/dispatcher-empty-content-impl-2026-06-27.md) — dispatcher-side fix implementation pattern for AE-21 (write_minimal_trace, empty content classification, prewarm best-effort, naming)
- [references/anti-patterns.md](references/anti-patterns.md) — execution anti-patterns with real precedents
- [references/autoresearch-commands.md](references/autoresearch-commands.md) — full command surface (init-run, eval, sweep, preflight)
- [references/dispatch-preflight-checklist.md](references/dispatch-preflight-checklist.md) — 派工前 5 步 preflight（brief 文件存在性 / working tree 状态 / trace 编号，2026-06-20 固化）
- [references/27b-mixed-commit-avoidance.md](references/27b-mixed-commit-avoidance.md) — 27B mixed commit 案例（E1 ef99ef16 含 v1.16 残留）+ reconcile best practice（004d2ca0 33 vs 58 untracked）
- [references/dispatcher-fallback-manual-delegate.md](references/dispatcher-fallback-manual-delegate.md) — dispatcher broken pipe fallback paths
- [references/dispatch-strategy.md](references/dispatch-strategy.md) — dispatch strategy three-part guard index: brief guard + idempotency + 27B scope check
- [references/ollama-embedding-replacement-2026-06-20.md](references/ollama-embedding-replacement-2026-06-20.md) — E2 Ollama embedding 替代 llama-server 18088 完整 recipe + 27B 主动发现 brief 漏列的 `~/.gbrain/config.json` + qwen2 GGUF pooling_type 修复（2026-06-20）
- [references/dispatcher-marker-only-sigkill-false-positive.md](references/dispatcher-marker-only-sigkill-false-positive.md) — 2026-06-20 E3 root-cause + fix pattern: marker-only SIGKILL false positive + bash source recursive risk + STATUS_FILE heartbeat recipe (commit `31b3220c`)
- [references/glm-5.2-heredoc-blindspot.md](references/glm-5.2-heredoc-blindspot.md) — GLM-5.2 blind spot on bash heredoc-in-$(...) diffs
- [references/hermes-upgrade-residue-handling.md](references/hermes-upgrade-residue-handling.md) — 5-step recovery when `hermes update` drops 139 M + 121 untracked into working tree; prevents 27B mixed commit (E1 lesson, 2026-06-20)
- [references/manual-multi-round-preflight.md](references/manual-multi-round-preflight.md) — preflight checklist + gate failure disposition matrix
- [references/manual-single-preflight.md](references/manual-single-preflight.md) — manual_single idempotency guard + brief guard + 27B scope check (prevent duplicate commit on re-dispatch)
- [references/meta-harness-rationale.md](references/meta-harness-rationale.md) — trace capture rationale (Meta-Harness, arXiv 2603.28052)
- [references/model-tiers.md](references/model-tiers.md) — model tier description, endpoint, 12B-removal rationale
- [references/no-change-diagnostic.md](references/no-change-diagnostic.md) — three-path diagnostic for dispatcher no_change classifications
- [references/round-isolation.md](references/round-isolation.md) — pre-next-round checklist and stop conditions
- [references/review-gate-outage-playbook.md](references/review-gate-outage-playbook.md) — 5-step playbook for `scripts/review_gate.sh --tier high` failure (GLM 422 / Codex 401 / etc.)
- [references/review_gate_outage_2026-06-19.md](references/review_gate_outage_2026-06-19.md) — full 2026-06-19 incident root-cause + recovery transcript
- [references/trace-namespace-preflight-2026-06-19.md](references/trace-namespace-preflight-2026-06-19.md) — trace namespace collision incident + preflight fix
- [references/trace-schema.md](references/trace-schema.md) — trace JSON schema with field-by-field rationale
- [references/verification-ledger.md](references/verification-ledger.md) — before/after-gate commands and verdict conventions
