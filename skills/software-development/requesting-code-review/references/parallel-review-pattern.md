# Parallel 3-Reviewer Code Cleanup Pattern

This is the detailed playbook for the Deep Parallel Review described in requesting-code-review SKILL.md.

## Reviewer Prompts (Fully Detailed)

### Reviewer 1 — Code Reuse

> Review this diff for code that duplicates functionality already in the codebase. Search utility modules, shared helpers, and adjacent files (use search_files / grep) for existing functions, constants, or patterns the new code could call instead of reimplementing. Flag:
> - New functions that duplicate existing ones
> - Hand-rolled logic that an existing utility already does (manual string/path manipulation, custom env checks, ad-hoc type guards, re-implemented parsing)
> 
> For each finding, name the existing thing to use and where it lives. Require `file:line` evidence. Drop findings that lack it.

### Reviewer 2 — Code Quality

> Review this diff for quality problems:
> - Redundant state (values that duplicate or could be derived from existing state; caches that don't need to exist)
> - Parameter sprawl (new params bolted on where the function should have been restructured)
> - Copy-paste-with-variation (near-duplicate blocks that should share an abstraction)
> - Leaky abstractions (exposing internals, breaking an existing encapsulation boundary)
> - Stringly-typed code (raw strings where a constant/enum/registry already exists)
> 
> For each, give the concrete refactor.

### Reviewer 3 — Efficiency

> Review this diff for efficiency problems:
> - Unnecessary work (redundant computation, repeated file reads, duplicate API calls, N+1 access patterns)
> - Missed concurrency (independent ops run sequentially)
> - Hot-path bloat (heavy/blocking work on startup or per-request paths)
> - TOCTOU anti-patterns (existence pre-checks before an op instead of doing the op and handling the error)
> - Memory issues (unbounded growth, missing cleanup, listener/handle leaks)
> - Overly broad reads (loading whole files when a slice would do)
> 
> For each, give the concrete fix and why it's faster or lighter.

## Conflict Resolution

When reviewers disagree (Reviewer 1: "use existing util X"; Reviewer 3: "X is slow, inline it"):

**Resolution order:** correctness > the user's stated focus > readability/reuse > micro-perf

- Don't apply a perf "fix" that hurts clarity unless the path is genuinely hot
- When two suggestions are mutually exclusive and defensible, pick the one that touches less code and note the alternative

## When NOT to Use

- Diff is under ~100 lines (single reviewer from Step 5 is sufficient)
- User says "skip verification" or "just commit"
- Documentation-only changes
- Pure config tweaks
