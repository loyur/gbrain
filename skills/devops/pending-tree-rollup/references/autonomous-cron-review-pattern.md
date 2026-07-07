# Autonomous Cron-Triggered Review Pattern

> Cron job (e.g. `白虎日常代码审查`, daily 18:30) runs as the reviewer itself —
> no dispatch from 大象, no `delegate_task`, no manual `hermes --profile baihu chat`.
> The cron payload contains the full review workflow.

## When This Pattern Applies

- A cron job's payload (`kind: agentTurn`) contains detailed review instructions
- The executing agent IS the reviewer (runs under baihu/zhuque profile via cron scheduler)
- No user is present — the job must run fully autonomously
- Typical schedule: daily post-market (18:30) to sweep accumulated workspace changes

## vs Dispatched Review (pending-tree-rollup main flow)

| Aspect | Dispatched (main 6-step) | Autonomous cron (this pattern) |
|--------|--------------------------|-------------------------------|
| Trigger | User says "review all uncommitted" | Cron schedule fires |
| Reviewer | 白虎 dispatched via `hermes --profile baihu chat` | Cron job's own agent context |
| Brief source | 大象 generates from workspace triage | Embedded in cron payload |
| Output | 3-way report (PASS/FAIL/待确认) | Direct commit (PASS) or alert (BLOCKED) |
| FAIL handling | Dispatch 朱雀 | Flag as BLOCKED in delivery, no auto-fix |
| Notification | Silent if clean; report to user | `delivery.mode=errors` → silent on success |

## Verification Technique Toolkit

These lightweight checks apply to ANY batch review, whether cron-triggered or dispatched:

### 1. Python AST Parse (syntax gate)

Fastest correctness check — catches syntax errors in <1s without running tests:

```bash
for f in $(git diff --name-only HEAD; git ls-files --others --exclude-standard | grep '\.py$'); do
  [ -f "$f" ] && python3 -c "import ast; ast.parse(open('$f').read()); print('OK: $f')" 2>&1
done
```

### 2. Cross-File Import Verification

When a symbol was moved/extracted to a shared module, verify all callers import it:

```bash
grep -rn "<symbol_name>" <search_dir>/ 2>&1 | head -20
```

Check: (a) imported in every file that should use it, (b) no stale old-location imports, (c) `__pycache__` doesn't mask broken imports.

### 3. SQL Refactor Logic Analysis

For query changes, reason about the semantic transformation (don't just eyeball):

- **Restrictiveness**: Is new WHERE more restrictive, more permissive, or equivalent?
- **NULL handling**: Does `COALESCE` cover all nullable columns? Are `OR col IS NULL` guards present?
- **Param count**: Does `params` list length match `%s` placeholder count?
- **CASE WHEN removal**: When simplifying `CASE WHEN flag THEN col_a ELSE col_b`, verify the flag's default behavior is preserved.

Document the analysis in one line (e.g., "more conservative: both created_at AND pub_date must be recent").

### 4. Security Scan (all states)

```bash
# Staged + unstaged added lines
git diff HEAD | grep "^+" | grep -iE "(api[_-]?key|secret|password|token|passwd)\s*=\s*['\"][^'\"]{6,}['\"]" || true

# Untracked files
for f in $(git ls-files --others --exclude-standard); do
  grep -iE "(api[_-]?key|secret|password|token)\s*=\s*['\"][^'\"]{6,}['\"]" "$f" 2>/dev/null
done
```

Always append `|| true` to grep to avoid false-failure on zero matches.

### 5. Untracked File Hygiene

```bash
git status --short | grep '^??' | grep -vE '\.md$|\.yaml$|\.json$|\.sh$|\.py$' || true
```

Reject `.pyc`, temp files, binary artifacts, cache directories. Only documentation/code/config should be untracked.

## Batch Commit Hygiene

When all checks pass and changes are low-to-medium risk:

```bash
git add -A
git commit -m "review: <category-grouped summary>

<bullet list: what was reviewed, key verification results>"
git status   # must show clean
```

Group commit message by category (rules, scripts, skills, references) for readability. Include verification evidence (AST pass count, security scan result) in the message body.

## Notification Rules (cron-specific)

- **No uncommitted changes**: respond `[SILENT]` or exit 0 without notification
- **All passed + committed**: send brief summary only if substantive commits were made
- **BLOCKED (needs human)**: send alert with file list + issue description
- Delivery mode `errors` means silent on success — don't spam the channel

## Session Example

2026-07-07 18:30 daily review: 26 files (15 modified + 2 staged + 9 untracked).
Categories: rules layer (3), Python scripts (3), SKILL.md docs (11), references (9).
All checks passed (AST parse OK, no secrets, imports verified, SQL logic sound, no dirty files).
Single batch commit `4997320f`, working tree clean.
