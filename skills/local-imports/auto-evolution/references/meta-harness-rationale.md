# Meta-Harness Rationale

> Reference file extracted from `SKILL.md` §Execution Trace Capture.
> This file holds the full Meta-Harness (arXiv 2603.28052) rationale; SKILL.md
> holds a short pointer.

The trace capture discipline is informed by Meta-Harness (arXiv 2603.28052):
a proposer that sees past candidates' full **source + scores + execution
traces** improves far more than one given only scores or summaries.

## Why traces, not summaries

- Summaries compress too aggressively and lose the root cause of every
  failure.
- A proposer that reads only scores cannot recover *why* a candidate failed
  — whether it never triggered (`quick_validate`), triggered but missed a
  required field (`grader`), or triggered and scored well yet regressed
  versus baseline (`comparator`).
- The trace is the proposer's memory across days. The wiki record is the
  index, the trace is the memory.

## In Hermes terms

- The trace file `reports/agent_artifacts/<date>/trace_<NN>.json` is the
  full execution memory of one round.
- The AI wiki record `~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md`
  points to the trace directory; it does not inline the trace.
- A reader needing the root cause opens the trace, not the wiki.

## Cost / benefit

- Traces are cheap disk. Keep them indefinitely; do not auto-clean.
- The cost of one missed improvement because a future proposer cannot recover
  the root cause of a past failure is far higher than the storage cost.
- This is the same reason the 06-17 trace series (4 rounds, ~25 KB total) is
  archived: each round is a tiny lesson the next run would otherwise have
  to rediscover.
