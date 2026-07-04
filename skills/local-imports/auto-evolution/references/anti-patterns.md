# Anti-Patterns (Full List)

> Reference file extracted from `SKILL.md` §Anti-Patterns.
> This file holds the full list; SKILL.md holds a short pointer and a
> one-line reminder for the most common pitfalls.

The full anti-pattern list for the daily auto-evolution loop:

- Cron editing files without Zhuque planning; treating model output as final
  review.
- Optimizing multiple targets in one run; landing speculative improvements
  without baseline.
- Pulling high-consequence work into daily loop instead of recording as
  excluded.
- Calling legacy review scripts (`scripts/codex_review_gate.sh` or
  `scripts/opencode_review_gate.sh`) instead of unified
  `scripts/review_gate.sh`.
- Treating MacClaw AI wiki as git evidence; trying to commit/rollback wiki
  records.
- **Leaving stale script references** after refactor/rename — grep full file
  for old names, fix all matches before run completes.
- **Returning [SILENT] instead of wiki record** — Cron must NEVER skip the
  wiki record once the auto-evolution task is due or any Brief/wiki record is
  written. If no target found, outcome is `no_change` with explanation.
  `[SILENT]` is only valid when no task was due and no record-worthy run
  occurred; do not let a generic delivery instruction override the skill's
  mandatory run record.
- **Unverified write-only records** — In tool-gap fallback, still verify with
  any read-only tools available (for example `read_file`) that the Brief,
  daily record, and index were written. If readback is unavailable, say so
  explicitly in both final report and wiki record instead of implying full
  verification.
- **Dispatching without execution tools** — If `delegate_task`, `terminal`,
  `cronjob`, and Kanban are all unavailable, set outcome `blocked`, list
  missing tools, write wiki. See
  `references/2026-06-13-tool-gap-fallback.md`.
- **Using `~/` or `$HOME`-relative wiki paths from cron subagents** — Wiki
  records MUST land under the `.hermes` runtime-memory root (gitignored), NOT
  under the `hermes-agent` source-repo root. The relative form
  `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md` is
  interpreted from the **`.hermes` root** (i.e. absolute
  `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md`).
  Reading it as relative to `hermes-agent/` puts the file in the source repo,
  where it is NOT gitignored and will be picked up as a source change (see
  2026-06-11 and 2026-06-12 records committed in `3d36729`, violating this
  skill's own "wiki records are no-git" rule). In report/record content prefer
  the absolute `~/.hermes/...` form to remove the dual-root ambiguity. If the
  file-writing tool requires relative paths, anchor them to `~/.hermes`, not
  the source repo. See `references/ai-wiki-path-anti-pattern.md`.
- **Compressing the execution trace to a score/summary** — Truncating a
  candidate's `raw_output_log` to the first few lines, or storing only the
  final score/outcome in the trace, is the exact failure Meta-Harness (arXiv
  2603.28052) warns against. A proposer reading only summaries cannot recover
  the root cause of past failures and underperforms one with full trace
  access. Always write the full stdout to the sibling `.log` and keep
  `evaluation.detail` concrete; the wiki record points to the trace, it does
  not replace it.
- **Judging a candidate by a single eyeballed number** — "Reran the command,
  the number looked better" is not evaluation. Every candidate must pass the
  three stages (quick_validate → grader → comparator); the stage that failed
  is the lesson the next run reads. A flat or ambiguous delta restores the
  snapshot — the daily loop never lands a speculative improvement.
- **Skipping the trace for a discard** — A restored/discarded candidate
  without a trace is a lost lesson. Write `trace_<NN>.json` with
  `decision: restore` and the failing stage's detail even when the patch was
  thrown away; the discard traces are what stops the next run from proposing
  the same dead end.

### AI Wiki Path Anti-Pattern（2026-06-11/12 实战）

**Using ~/ or $HOME-relative wiki paths from cron subagents** is the wrong shape for wiki records. Wiki records MUST land under the `.hermes` runtime-memory root (gitignored), NOT under the `hermes-agent` source-repo root.

**Why**: The relative form skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md is interpreted from the .hermes root, i.e. absolute ~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md. Reading it as relative to hermes-agent/ puts the file in the source repo, where it is NOT gitignored and will be picked up as a source change (see 2026-06-11 and 2026-06-12 records committed in 3d36729).

**How to write it correctly**:
- In report/record content, prefer the absolute ~/.hermes/... form to remove the dual-root ambiguity.
- If the file-writing tool requires relative paths, anchor them to ~/.hermes, not the source repo.
- Wiki records are no-git experience records: no wiki commit, no rollback, no nested gate steps.

**What "no-git" means in practice**:
- The path is under skills/rainevo/memory/... (gitignored).
- The record is left uncommitted.
- The record is NOT included in CODEX_REVIEW_PATHS or CODEX_REVIEW_AUTO_COMMIT_PATHS.
