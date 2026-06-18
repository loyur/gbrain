# Verification Ledger (Full List)

> Reference file extracted from `SKILL.md` §Verification Ledger.
> This file holds the exact verification commands; SKILL.md holds a short
> pointer.

Record exact commands and short verdicts; do not summarize a check not run.

## Before source gate

1. `python3 scripts/skill_lint.py check skills/local-imports/auto-evolution --strict`
2. One relevant follow-up check (e.g. `--help`, `git check-ignore -v`,
   `git status`)
3. `git diff -- <allowed-source-paths>`

The `skill_lint --strict` invocation above is the canonical specialized
check; it covers `TOO_MANY_TOKENS`, `LONG_CODE_BLOCK`, `SENSITIVE_NETWORK`
and the frontmatter shape. The follow-up check should be chosen per
candidate (e.g. `bash -n` for shell scripts, `python3 -m py_compile` for
Python, `pytest` for test changes).

## After source gate

1. `git show --stat --name-only --oneline --no-renames HEAD` — confirm
   only allowed paths committed.
2. `git status --short -- <allowed-source-paths>` — confirm clean.
3. `git -C <wiki-root> log --oneline -1` — no wiki hash advance.
4. `git -C <wiki-root> status --short -- <wiki-paths>` — uncommitted
   runtime memory.

## What "verdict" means

A verdict is a short string that records what the command actually showed,
not a pass/fail flag:

- For `skill_lint --strict`: the warn/error count and which codes fired.
- For `pytest`: the passed/failed count and the failed test name.
- For `git show`: the commit hash and the path list.
- For `git status`: clean or the untracked list.

If a check was not run, the entry is missing — do not paraphrase, do not
infer. The trace + wiki record are auditable artifacts.
