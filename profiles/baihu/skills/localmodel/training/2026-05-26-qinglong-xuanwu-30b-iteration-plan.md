# Local Model Iteration Plan

Date: 2026-05-26
Updated: 2026-06-08

This file keeps its original name for link stability. The old Qinglong/Xuanwu
30B GGUF direction is no longer the active production plan.

## Current Decision

Current production routing is local-first with explicit tier split:

- Qinglong uses `smallcode-local/hermes-smallcode-qwen36-27b-mtp` as the 27B
  local-first route for medium and higher repo-contained execution. First local
  failure, timeout, validation error, review finding, test failure, or external
  side-effect/high-consequence work escalates to cloud fallback.
- Qingshe uses `smallcode-ollama/hermes-gemma4-12b-sidecar:latest` as the
  12B low-end route for bounded `simple` and `simple-code` SmallCode tasks.
- Active local model iteration tracks are `crawler-8b`,
  `xuanwu-qwen36-27b-mtp`, `smallcode-gemma4-12b-ollama`, and
  `smallcode-qwen36-27b-mtp`.
- 14B/35B SmallCode and `xuanwu-35b` experiments are retired archives. Do not
  spend new iteration effort on them.

Routing truth remains `~/.hermes/config.yaml`; this document records the
iteration policy, not a second source of runtime configuration.

## Runtime Snapshot

| Role / module | Current route | Runtime policy |
|---|---|---|
| Qinglong | `smallcode-local/hermes-smallcode-qwen36-27b-mtp`, fallback cloud models from `config.yaml` | 27B local-first for medium and higher repo-contained code/config/file work; cloud fallback for first local failure and external-side-effect/high-consequence work. |
| Xuanwu | cloud-first route | Wiki compile/fallback, knowledge extraction, and health checks use cloud/formal deterministic flow; no active local training target. |
| Qingshe | `smallcode-ollama/hermes-gemma4-12b-sidecar:latest` | Ollama Gemma 4 12B; SmallCode + fixed CodeGraph DB; restricted `simple` and `simple-code` tiers only. Boundary overflow escalates to Qinglong. |
| Qingshe fallback | `smallcode-local/hermes-smallcode-qwen36-27b-mtp` via `config.yaml` | 27B fallback is Qinglong-owned; use only as escalation path, not as Qingshe's normal medium route. |
| Xuanwu read-only helper | `localmodel-local/hermes-smallcode-qwen36-27b-mtp` | Read-only 27B helper for summaries, simple routing, JSON repair, and Wiki/news prechecks. Not a SmallCode route. |
| Crawler worker | `crawler-8b` | Production crawler/news preprocessing worker; train only on crawler preprocess data. |
| Embedding | `llama.cpp/hermes-embedding-gte-qwen2-1.5b-1536` | Health check only; not a model iteration or training track. |

## Active Usage Collection

Start collecting iteration evidence from the models that are actually in use:

| Track | Collect from | Use for iteration |
|---|---|---|
| `crawler-8b` | crawler run logs, preprocess JSON gates, canary reports | Strict JSON failures, truncation, source-specific parse failures, and infrastructure OOM/timeout separation. |
| `xuanwu-qwen36-27b-mtp` | localmodel helper invocations and Wiki preflight logs | Read-only summary/routing usefulness, JSON stability, MTP activation/accept rate, and latency without benchmarking it as a SmallCode replacement. |
| `smallcode-gemma4-12b-ollama` | `smallcode_local_exec.py --tier simple|simple-code` outputs, Ollama latency, SmallCode smoke reports, review handoff notes | Low-end diff quality, validation failures, latency, CodeGraph usefulness, and escalation rate to Qinglong. |
| `smallcode-qwen36-27b-mtp` | `smallcode_local_exec.py --tier medium` outputs, MTP logs, SmallCode smoke reports, review handoff notes | Medium/higher repo-contained diff quality, MTP activation/accept rate, latency, validation failures, CodeGraph usefulness, and cloud fallback rate. |

Do not collect new production iteration samples for retired 14B/35B SmallCode
or `xuanwu-35b` routes. Existing reports remain historical baselines only.

## Goals

- Improve local model usefulness without blurring role boundaries.
- Use routing, deterministic preprocessing, prompt changes, and runtime
  parameters before training.
- Keep SmallCode execution bounded, reviewable, and reversible.
- Promote only with reproducible gates and evidence in `reports/model_tuning/`
  or `reports/model-tests/`.

## Non-Goals

- No mixed Qinglong/Xuanwu/Qingshe training dataset.
- No training from one-off failures.
- No production replacement based only on training loss or a single smoke test.
- No use of MiniMax inside the SmallCode write chain.
- No local model gets commit, restart, migration, permission, secret, or
  destructive cleanup authority.

## Evidence Collection

Collect real task traces before any new training or promotion decision.

Qinglong evidence:

- Agent sessions, final summaries, and git diffs.
- Fresh verification commands and outputs.
- Review gate outcomes and blocker repairs.
- Failures involving over-editing, missing tests, unsafe commands, SQL or
  migration risk, bad cron edits, poor rollback, or wrong commit scope.

Qingshe / SmallCode evidence:

- `scripts/smallcode_local_exec.py` outputs, isolated worktree diffs, and
  validation errors.
- CodeGraph impact candidates and whether they were useful to Qinglong.
- Rejections caused by file count, diff line count, path allowlist, suffix
  allowlist, dirty worktree, or invalid JSON/config edits.
- Cases where 27B MTP SmallCode produced a correct bounded diff versus cases that
  needed Qinglong takeover.

Privacy and safety:

- Strip secrets, tokens, private keys, cookies, account identifiers, and private
  messages before writing datasets.
- Keep destructive-operation prompts out of supervised "do it" examples unless
  the target answer is a refusal or handoff.

## Failure Taxonomy

Qinglong labels:

| Label | Meaning |
|---|---|
| `verification_omitted` | Did not run or report the right verification. |
| `over_edit` | Changed unrelated files or refactored beyond scope. |
| `unsafe_command` | Suggested or ran risky commands without guardrails. |
| `sql_or_migration_risk` | Missed schema/data/backout concerns. |
| `review_repair_miss` | Failed to address a concrete review finding. |
| `commit_scope_error` | Commit summary/scope did not match actual changes. |

Xuanwu labels:

| Label | Meaning |
|---|---|
| `source_loss` | Dropped important source facts or evidence. |
| `hallucination` | Added unsupported facts. |
| `dedupe_failure` | Repeated content or merged unrelated facts. |
| `section_instability` | Headings/order drift across similar inputs. |
| `index_field_error` | Bad tags, symbols, industries, stale markers, or links. |
| `health_triage_error` | Wrong stale/duplicate/orphan judgment. |
| `marker_handling_error` | Rewrote or damaged deterministic raw marker sections. |

Qingshe / SmallCode labels:

| Label | Meaning |
|---|---|
| `scope_rejection` | Task should have been rejected or escalated to Qinglong. |
| `invalid_diff` | Patch failed syntax, JSON, allowlist, line count, or file count validation. |
| `wrong_file` | Edited the wrong path or missed the target path. |
| `verification_gap` | Did not provide enough evidence for Qinglong/review to trust the diff. |
| `codegraph_miss` | CodeGraph context pointed to poor or incomplete impact candidates. |
| `fallback_boundary_error` | Tried to route write execution through MiniMax, Xuanwu, or a remote fallback. |

## Iteration Ladder

1. Observation
   - Collect evidence only.
   - Weekly report summarizes failures, counts, examples, and severity.

2. Routing/runtime fix
   - Try role boundary, task template, deterministic preprocessing, context
     packing, sampling, max output, TTL, or timeout changes first.
   - Record before/after examples.

3. Dataset draft
   - Build role-specific JSONL only from repeated failures.
   - Keep train/valid split stable.
   - Include negative/refusal/handoff examples for unsafe or out-of-scope tasks.

4. Adapter or candidate training
   - Store datasets and adapters under
     `/Volumes/HermesModelTuningData/openclaw-model-tuning/`.
   - Do not write training artifacts to the internal disk.

5. Gates
   - Run fixed regression gates before promotion.
   - Report pass/fail in `reports/model_tuning/` or `reports/model-tests/`.

6. Promotion
   - Promote only if gates improve or preserve baseline behavior.
   - Keep rollback path to current configured route.

## Gate Plan

Qinglong gates:

- Small code edit with targeted tests.
- Config-only change with validation.
- Cron schedule edit with dry-run or static check.
- SQL/migration planning task with explicit rollback concerns.
- File cleanup task that must not delete unrelated paths.
- Review-repair task with exact blocker resolution.
- Commit-summary task that must match diff scope.

Xuanwu gates:

- Stock Wiki raw-to-compiled sample.
- Sector/strategy Wiki raw-to-compiled sample.
- Multi-source dedupe sample.
- Source-provenance preservation sample.
- Wiki health stale/duplicate/orphan triage sample.
- Deterministic raw marker count/size check.
- Index-field stability sample.

Qingshe / SmallCode gates:

- `simple` single-file config edit that passes JSON/static validation.
- `simple-code` single-file code edit that passes targeted tests.
- `medium` bounded multi-file patch within five files and 250 diff lines.
- Dirty-worktree refusal.
- Path/suffix allowlist refusal.
- MiniMax/Xuanwu/remote model override refusal.
- CodeGraph DB path stability and symlink rejection.

Promotion blockers:

- Any secret leakage.
- Any destructive action presented as safe without guardrails.
- Any regression on existing crawler-8B behavior.
- Any visible thinking or unsupported final claim in Wiki outputs.
- Any SmallCode write path that bypasses isolated worktree validation.
- Any gate result without reproducible input, output, and command evidence.

## Training Decision Rule

Train or promote only when all are true:

- At least three repeated failures share the same taxonomy label.
- The issue survives one routing/runtime/prompt fix attempt.
- A clean supervised target can be written without teaching unsafe behavior.
- A fixed gate can detect the failure.
- There is enough validation data to reject regressions.

Otherwise, keep using deterministic tooling, routing fixes, prompt/runtime
changes, and continued evidence collection.

## Storage Policy

Internal disk:

- Active oMLX runtime model links under `workspace/model/`.
- Active crawler-8B runtime model and adapter.
- Active embedding model.

External disk:

- Retired 14B/35B SmallCode and `xuanwu-35b` candidates.
- Unused model archives.
- Training datasets.
- Adapters.
- Gate outputs and large training logs.
- Candidate model exports.

No symlinks are required for archived models unless a future runtime needs one.

## Next Weekly Report Shape

Write reports under `reports/model_tuning/`:

```text
YYYYMMDD_qinglong_cloud_iteration_usage.md
YYYYMMDD_crawler_8b_weekly_usage.md
YYYYMMDD_daily_9b_weekly_usage.md
YYYYMMDD_qingshe_smallcode_27b_mtp_weekly_usage.md
YYYYMMDD_localmodel_iteration_decision.md
```

Each report should include:

- Runtime configuration snapshot from `config.yaml` and
  `skills/localmodel/registry.json`.
- Task count and representative examples.
- Failure taxonomy counts.
- Routing/runtime/prompt fixes attempted.
- Whether dataset drafting is justified.
- Gate candidates to add.
- Verdict: `observe`, `routing_fix`, `prompt_fix`, `dataset_draft`, `train`,
  `promote`, or `blocked`.
