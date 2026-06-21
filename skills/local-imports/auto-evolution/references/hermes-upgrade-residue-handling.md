# Hermes Upgrade Residue Handling (2026-06-20 实战)

## Problem

`hermes update` / `brew upgrade hermes` / any binary replacement mid-session:
1. **Kills in-flight subagents** — the background `hermes chat -q` 27B/青龙 process gets SIGKILL when the binary is replaced. The commit may or may not have landed.
2. **Drops ~139 M + 121 untracked files** into the working tree (hermes 0.16→0.17: `profiles/*/config.yaml`, `skills/*/SKILL.md` bumps, `D` for retired skills, `profiles/<p>/*` new runtime cache).
3. **Builds up pre-existing M that tricks 27B into mixed commits** (E1 ef99ef16: ＋282 lines v1.16 routing-brain residual committed together with Brief Guard).

## 5-Step Recovery Protocol

### Step 1: Snapshot Version

```bash
hermes --version
# Before vs After comparison
```

### Step 2: Commit Git-Tracked Upgrade Changes

Write a brief: `scope: git add -u (14 M + 5 D), commit "chore(infra): hermes 0.17 update — profiles + skills upgrades + legacy cleanup"`. Do NOT stage untracked profiles runtime artifacts.

### Step 3: Separate Untracked into 3 Buckets

```bash
# 32 runtime cache (.gitignore rejects naturally or needs new rules):
grep '^??' | grep -iE 'snapshot|cache|usage|update_check|processes|sessions|lsp|bin/'

# 55 bundled skills (from hermes upstream — keep untracked):
grep '^??' | grep -E 'profiles/[^/]+/skills/[a-z-]+/'

# ~34 task artifacts (references, templates, scripts — commit eligible):
grep '^??' | grep -vE 'snapshot|cache|usage|update_check|processes|sessions|lsp|bin/|profiles/[^/]+/skills/[a-z-]+/'
```

### Step 4: Guard Against 27B Mixed Commit (E1 Lesson)

All subsequent dispatch briefs targeting skills that may overlap with upgrade residues MUST include:

```markdown
**working tree notice**: this session ran `hermes update` earlier — ~139 M + 121 untracked
residues exist in the working tree but are OUT OF SCOPE. **Do NOT** use `git add -A` or
`git add .`. Stage only the files listed in `allowed_files`. Verify with
`git show --stat HEAD` before announcing DONE.
```

### Step 5: Preflight (before any hermes upgrade)

```bash
pgrep -fl "hermes.*chat.*--yolo" | grep -v grep
# If any, warn user subagents will be killed
CUR=$(cd $HOME/.hermes && git log -1 --oneline)
# After upgrade compare with above
```

## Historical Incident

| Date | Upgrade | Effect | Resolution |
|------|---------|--------|------------|
| 2026-06-20 09:13 | hermes 0.16→0.17 | killed E3 subagent; 139 M + 121 untracked; E1 commit mixed v1.16 residual | Step 2 → commit `2602e31d`; E1 accepted by user |
