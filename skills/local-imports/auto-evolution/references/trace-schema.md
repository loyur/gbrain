# Trace JSON Schema

> Reference file extracted from `SKILL.md` §Execution Trace Capture.
> This file is the canonical full schema; SKILL.md holds the short pointer.

Write one trace file per round to `reports/agent_artifacts/<date>/trace_<NN>.json`:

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

## Why this schema

- The `evaluation` block carries the three stage verdicts (`quick_validate` /
  `grader` / `comparator`) so a future proposer reading only the trace recovers
  the root cause, not just the score. This is the Meta-Harness (arXiv 2603.28052)
  compression lesson: summaries throw away the lesson; the trace does not.
- `raw_output_log` is the sibling `.log` path. The candidate's full stdout goes
  there, not into the JSON. The wiki record points to the trace, not the
  inline content.
- `preimage_hashes` make the candidate reversible from snapshot without
  needing upstream git history.

## What counts as `decision`

- `keep` — comparator said strictly better (or repro fixed). Patch lands.
- `restore` — any stage failed. Snapshot restored, trace still written, the
  discard trace is as valuable as the keep trace.
- `blocked` — excluded authority required; cannot separate from no-git
  records; do not guess.

## When to write a trace

- Every candidate round. One trace per round, one trace_dir per run.
- The wiki record points to the directory; it does not inline the traces.
