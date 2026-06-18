# AI Wiki Path Anti-Pattern

> Reference file extracted from `SKILL.md` §Anti-Patterns (line 332).
> This file holds the full rationale for the path rule; SKILL.md holds the
> short pointer.

## The rule

**Using `~/` or `$HOME`-relative wiki paths from cron subagents** is the wrong
shape for wiki records. Wiki records MUST land under the `.hermes` runtime-memory
root (gitignored), NOT under the `hermes-agent` source-repo root.

## Why

The relative form `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md`
is interpreted from the **`.hermes` root**, i.e. absolute
`~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md`.

Reading it as relative to `hermes-agent/` puts the file in the source repo,
where it is NOT gitignored and will be picked up as a source change. This has
already happened: see 2026-06-11 and 2026-06-12 records committed in `3d36729`,
which violated this skill's own "wiki records are no-git" rule.

## How to write it correctly

- In report/record content, prefer the absolute `~/.hermes/...` form to remove
  the dual-root ambiguity.
- If the file-writing tool requires relative paths, anchor them to
  `~/.hermes`, not the source repo.
- Wiki records are no-git experience records: no wiki commit, no rollback, no
  nested gate steps.

## What "no-git" means in practice

- The path is under `skills/rainevo/memory/...` (gitignored).
- The record is left uncommitted.
- The record is NOT included in `CODEX_REVIEW_PATHS` or
  `CODEX_REVIEW_AUTO_COMMIT_PATHS`.
- The record is the index for the trace directory, not the evidence.
