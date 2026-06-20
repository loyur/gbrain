# Manual Single Preflight — Idempotency + Brief Guard + 27B Scope Check

> Three checks to run for a `manual_single` auto-evolution run, **after the brief
> is received but BEFORE fresh verification / the Patch Loop**. Together they stop
> the most common `manual_single` waste: re-dispatching a brief that already
> landed, judging 27B out-of-scope from a noisy working tree, and acting on a
> brief that forgot to name its allowed files.

Origin: 2026-06-20 E9 — 27B has no memory across dispatches, so a re-dispatched
`manual_single` brief produces a duplicate commit. This reference is the full
triple behind the §Run Modes → "manual_single idempotency guard" subsection.

## 1. Idempotency guard (prevent duplicate commit on re-dispatch)

### When
Every `manual_single` dispatch, after the brief is received, before any write.

### Why
A cron retry, a dispatcher timeout that actually succeeded, or a human
re-trigger can re-send the SAME brief to the 27B tier. The 27B has no built-in
memory that it already landed the change, so it re-applies the patch and emits a
**duplicate commit**. The guard compares the last landed commit on the brief's
`allowed_files` against the brief's `expected_commit_hash` and short-circuits.

### Check

```bash
cd /Users/loyuruan/.hermes

# brief_expected_commit_hash = the hash the brief expects to produce/match
# allowed_files              = the comma/space list from brief.allowed_files
if [[ -n "${brief_expected_commit_hash:-}" ]]; then
  last=$(git log --oneline -1 -- <allowed_files>)
  if [[ "$last" == *"$brief_expected_commit_hash"* ]]; then
    echo "already done at $brief_expected_commit_hash, skip re-dispatch"
    exit 0   # outcome=no_change, reason="already landed at <hash>"
  fi
fi
```

### Rules
- Keys on `brief.expected_commit_hash` scoped to `allowed_files` only (not the
  whole repo), so an unrelated later commit on another path cannot falsely
  satisfy the guard.
- If the brief carries **no** `expected_commit_hash`, the guard is a no-op (first
  run, or brief author omitted the field). Log
  `no expected_commit_hash in brief, idempotency guard skipped` in the trace and
  proceed normally — do NOT block first runs.
- `exit 0` here means outcome `no_change` with reason `already landed at <hash>`,
  **not** `success`. Write the wiki entry accordingly so the run is auditable as
  `guard fired, no duplicate work`.
- This guard fires earliest — before the §Patch Loop step 0 MANDATORY preflight
  and the step 11 fresh verification. It complements, never replaces, them.
- Use `git log -- <allowed_files>` (what landed), never `git status` (working
  tree noise). See check 3 below.

### Dispatch-hygiene companion (§Run Modes → Dispatch strategy)
Before dispatch, run `git log -1 --oneline` and confirm the last commit hash
matches the expected last successful run — this is the rollback anchor if the
session is auto-aborted. The idempotency guard is the *post*-brief mirror of
that *pre*-dispatch anchor.

## 2. Brief guard (brief must name allowed_files + expected hash or absence)

### When
Immediately after receiving the brief, as part of the same pre-write window.

### Why
A brief that does not name its `allowed_files` cannot be idempotency-checked (the
`git log` scope is unknown) and cannot be scope-audited after 27B runs (there is
no allow-list to compare the staged diff against). This is the brief-author
discipline that makes checks 1 and 3 meaningful.

### Check
- `brief.allowed_files` is present and non-empty. If absent → reject the brief,
  do not dispatch; record `blocked, reason=brief missing allowed_files`.
- `brief.expected_commit_hash` is either present (re-run / re-dispatch scenario,
  enables check 1) or explicitly absent with a note `first run, no expected hash`
  (first attempt). A bare omission is tolerated but logged; a brief that re-runs
  the same target with NO expected hash is a smell — flag it.
- `brief.forbidden_files` is honoured: the guard's `allowed_files` and 27B's
  staged set must not intersect `forbidden_files`.

## 3. 27B scope check (git diff --cached, not git status)

### When
After 27B reports a `manual_single` run complete, before judging in/out of scope
and before the source gate.

### Why
Per SKILL.md Anti-Pattern / Pitfall AE-5: the working tree routinely carries
pre-existing M files from other sessions (hermes update residue, profile-config
drift, untracked files from other workflows). `git status --short` shows ALL of
them, so a quick read makes 27B look like it edited 20+ files when only the 2–3
files the brief allowed were actually staged. Judging from `git status` produces
false out-of-scope alarms and wrongful reverts.

### Check

```bash
cd /Users/loyuruan/.hermes

# What 27B actually staged for commit (the truth):
git diff --cached --stat

# What would land if a commit happened right now (staged + unstaged vs HEAD):
git diff --stat HEAD

# NOISE — do NOT judge scope from this alone:
git status --short
```

### Rules
- Judge 27B scope from `git diff --cached --stat`. If the staged set matches the
  brief's `allowed_files`, 27B behaved correctly and the rest is pre-existing
  working-tree noise.
- Only stage `allowed_files` when landing. The working tree's ~20 M files (hermes
  update residue) must NOT enter the commit. After commit, verify with
  `git show --stat HEAD` that only `allowed_files` landed.
- `git diff --stat HEAD` (vs `git diff --cached --stat`) shows what would
  actually land if a commit happened right now — use it as the would-land view,
  but the authoritative post-commit audit is `git show --stat HEAD`.

## Preflight checklist (manual_single, before any write)

```markdown
## Brief received
- [ ] brief.allowed_files present and non-empty (check 2)
- [ ] brief.expected_commit_hash present OR explicitly noted "first run" (check 2)
- [ ] idempotency guard run: git log --oneline -1 -- <allowed_files>
      does NOT match expected_commit_hash, OR guard is a documented no-op (check 1)

## After 27B reports complete
- [ ] git diff --cached --stat matches allowed_files (check 3)
- [ ] git show --stat HEAD (post-commit) contains ONLY allowed_files
```
