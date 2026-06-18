# Round Isolation (Full List)

> Reference file extracted from `SKILL.md` §Round Isolation.
> This file holds the full multi-round discipline; SKILL.md holds a short
> pointer.

For manual multi-round optimization requests, treat each round as a separate
source landing checkpoint inside one run. This checkpoint boundary exists
for source cleanliness, verification, and commit sequencing; it is not a
separate AI wiki entry.

## Before starting the next round

1. Confirm the previous round has a captured outcome, verification or gate
   result, and source commit hash or no-commit reason for the final run
   record.
2. Confirm target source paths are clean with a path-limited status such
   as `git status --short -- skills/local-imports/auto-evolution/SKILL.md`.
3. Confirm the AI wiki record paths to update:
   `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md` and
   `skills/rainevo/memory/MacClaw/ai/compiled/自动进化/index.md`.
4. Carry forward the previous round's source commit hash when one exists,
   plus the short summary and any lesson or residual risk for the final
   run record.

## Stop the sequence

Stop the sequence instead of starting another round if any source diff,
failed source gate, required source commit hash, or no-commit reason
remains unresolved.

## When this matters

- `daily_cron` mode: usually single round. Round isolation is a no-op
  unless the brief explicitly requests multi-round.
- `manual_single` mode: always single round.
- `manual_multi_round` mode: the only mode where this discipline is
  actually applied. The first round lands; the next round waits until
  the previous round's commit hash is in hand.
