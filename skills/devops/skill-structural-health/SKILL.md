---
name: skill-structural-health
version: 0.1.0
description: |
  Structural refactoring of bloated SKILL.md files — pitfalls extraction,
  reference cleanup, contract layer compaction, consistency validation,
  and version-bump workflow. Use when a skill has grown to 800+ lines,
  accumulated inline pitfalls, stale references, or lost its contract/top-level
  readability.
triggers:
  - "skill 重构"
  - "skill 结构健康"
  - "skill 太长了"
  - "整理 skill"
  - "skill structural health"
  - "skill refactoring"
  - "phase 1 safety refactoring"
  - "skill 安全重构"
  - "SKILL.md 太长了"
  - "SKILL.md 重构"
  - "skill cleanup"
  - "重构 SKILL.md"
---

# Skill Structural Health — SKILL.md Phase 1 安全重构

## Overview

Skills accumulate sediment over time: inline pitfalls (30-100 lines each), bloated reference directories, duplicate content, and a SKILL.md that grows from 200 lines to 1000+ lines. Phase 1 安全重构 restores a skill's **contract layer** — keeping the top-level SKILL.md as a navigable index (~300-400 lines) while extracting details to structured subdirectories.

**When to trigger this** (any one qualifies):

- SKILL.md > 800 lines with inline §Pitfalls taking >40% of content
- Reference directory has 25+ files with stale/duplicate one-shot records
- The skill lost its clear contract — a new reader can't understand what it does in one page
- A structural audit (like `skill-structural-health-audit`) recommends Phase 1
- Pitfall blocks are getting cross-referenced from other files → extraction overdue
- User says "整理一下这个 skill" or "这个 SKILL.md 太长了"

**Counter-triggers (not this skill's job)**:

- Creating a brand new skill → use `hermes-agent-skill-authoring` or `skillify`
- Evaluating skill quality → `skill-index`
- Optimizing skill performance → `skill-optimizer`

## Phase 1 Workflow

### Step 1: Assess — measure current state

```bash
SKILL_DIR="skills/<category>/<name>"
echo "=== SKILL.md lines ==="
wc -l "$SKILL_DIR/SKILL.md"
echo "=== Reference files ==="
ls "$SKILL_DIR/references/" 2>/dev/null | wc -l
ls "$SKILL_DIR/references/"
echo "=== Pitfalls assessment ==="
grep -c '^### Pitfall\|^## Pitfalls\|^### AE-' "$SKILL_DIR/SKILL.md" || echo "0 section headers"
echo "=== Version ==="
head -5 "$SKILL_DIR/SKILL.md"
```

Output the findings: current line count, reference count, pitfall count, current version.

### Step 2: Map the content to be extracted

Read the full SKILL.md. Identify four kinds of content:

| Content kind | Destination | Keep in SKILL.md? |
|---|---|---|
| Pitfall entries (AE-1~AE-N) | `pitfalls/<category>-<topic>.md` | One-line pointer + `pitfalls/index.md` link |
| Complete sub-protocols (full patch loop, activation checklist, review gate playbook) | `references/<name>.md` | Short pointer + link |
| Duplicate/overlapping reference files | Merge or delete | Update reference list |
| One-shot operational records | Merge essence or delete | Remove link |

### Step 3: Extract pitfalls — create `pitfalls/` directory

1. `mkdir -p "$SKILL_DIR/pitfalls/"`
2. Categorize each pitfall (INFRA / PROCESS / EXECUTION / GOVERNANCE or similar)
3. Create `pitfalls/index.md` — category table with summaries and status markers
4. Create one `<category>-<topic>.md` per pitfall cluster, each with sections:
   - `## 症状` (Symptoms)
   - `## 根因` (Root Cause)
   - `## 修法/纪律` (Fix/Discipline)
   - `## 涉及文件` (Files involved)
5. Content must be **directly extracted** from SKILL.md — not rewritten or condensed.

### Step 4: Clean up references

Use this decision matrix:

| If the file is... | Action |
|---|---|
| A one-time operational record (model replacement, embedding migration) | Delete via `git rm` |
| A resolved incident whose fix pattern is in dispatcher code | Delete, merge key cross-refs into a surviving reference that still needs them |
| A duplicate of content better captured elsewhere | Merge essence into target, delete original |
| Still independently valuable (full incident transcript, protocol) | Keep, but verify it's not 90% duplicate of another file |
| Content that should exist but doesn't yet (activation-checklist, patch-loop) | Create from extracted SKILL.md sections |

### Step 5: Compact SKILL.md to contract layer

The compacted SKILL.md should contain only:

1. **Frontmatter** — version bumped (e.g., 0.1.1 → 0.2.0), add `changelog` field documenting the refactoring
2. **Contract** — version, triggers, red lines, excluded set, git path rules, wiki record rules
3. **Run modes** — mode table with scope (keep dispatch strategy summary)
4. **Mandatory discipline** (not extractable — must stay in SKILL.md):
   - Timeliness rules
   - One-hypothesis-per-round rule
   - Trailess = failed
   - Wiki record mandatory
   - Tracked file = must commit
5. **Quick reference index** — table linking all `references/` and `pitfalls/`
6. **Path classification** — compact table
7. **AI Wiki Record template** — required fields (not extractable — template embedded in skill)
8. **Key protocol summaries** — one paragraph each for structured eval, execution trace, source gate scope (link to references for details)
9. **Anti-patterns** — one-line summary list (link to full `references/anti-patterns.md` in `auto-evolution` skill)
10. **Output requirements**
11. **Known system gaps**
12. **References** — full list of all `references/*.md` files

Aim for **250-400 lines** total.

### Step 6: Version bump + changelog

```yaml
version: 0.2.0
changelog: |
  0.2.0 (YYYY-MM-DD): Phase 1 安全重构 — pitfalls/ 外迁（N 条 pitfall → N 个独立文件）
    reference 精简（删除 N 个过时文件，合并 N 个精华到现存文件）
    SKILL.md 合约层重构（OLD 行 → NEW 行）
    version bump + changelog 字段引入
```

### Step 7: Consistency check

Verify every file reference resolves:

```bash
cd "$SKILL_DIR"
# Check pitfalls/index.md links all exist
grep -oP '\]\([^)]+\)' pitfalls/index.md | while read -r link; do
  f="${link#(}"
  f="${f%)}"
  [ -f "$f" ] || echo "BROKEN: $f"
done

# Check SKILL.md references links
grep -oP 'references/[^)]+' SKILL.md | while read -r ref; do
  [ -f "$ref" ] || echo "BROKEN: $ref"
done

# Check pitfalls links from SKILL.md
grep -oP 'pitfalls/[^)]+' SKILL.md | while read -r ref; do
  [ -f "$ref" ] || echo "BROKEN: $ref"
done
```

Also check:
- Deleted references not mentioned in any remaining file
- New files have correct frontmatter (if path_classification requires it)
- Cross-wikilinks between pitfalls files and reference files are correct

### Step 8: Run verification

```bash
# Run any existing verify script for this skill
# Check for project-specific verification scripts first
for script in "scripts/verify_*.py" "../../scripts/verify_*.py" "scripts/lint_*.py"; do
  for f in $script; do
    [ -f "$f" ] && python3 "$f" && echo "✅ $f passed" || echo "⚠️ $f — check needed"
  done
done
# If no verify script exists, do a manual spot-check:
# - verify 3 random references exist
# - verify pitfalls/index.md links resolve
```

Fix any broken references and re-run until PASS.

### Step 9: Stage + review gate + commit

```bash
cd ~/.hermes
git add skills/<category>/<name>/
git status --short   # confirm only this skill dir changed

CODEX_REVIEW_PATHS="skills/<category>/<name>" \
CODEX_REVIEW_AUTO_COMMIT_MESSAGE="refactor(<scope>): version X.Y.Z — pitfalls/外迁 + reference 精简 + SKILL.md 合约层重构" \
bash ~/.hermes/scripts/review_gate.sh --tier low

# Verify commit scope
git show --stat HEAD
```

## Common Pitfalls (of this skill itself)

1. **Skipping consistency check** — after restructuring, broken wikilinks are silent until someone follows them. Always run the grep-based link checker.
2. **Not running existing verify scripts** — some skills have a `verify_*.py` that checks file existence. Always run it.
3. **Over-compressing SKILL.md** — contract layer should still be 250-400 lines. Under 200 lines means you removed too much discipline that should remain inline.
4. **Missing changelog entry** — always add `changelog` field to frontmatter so the origin of the structural change is auditable.
5. **Forgetting `git rm` for deleted references** — `rm file` without `git rm` leaves the deleted file tracked by git. Always use `git rm` for deletion.
6. **Session truncation** — this workflow takes 5+ rounds of tool calls. If interrupted mid-way, the files written so far are on disk but steps 7-9 are incomplete. Note the incomplete state clearly.

## Verification Checklist

- [ ] `pitfalls/index.md` + all pitfall files created, content extracted from SKILL.md
- [ ] Stale reference files deleted (via `git rm`), duplicates merged
- [ ] SKILL.md ≤ 400 lines (from whatever it was before)
- [ ] SKILL.md frontmatter version bumped with changelog entry
- [ ] Any existing verify script passes (0 failures)
- [ ] `git show --stat HEAD` confirms only the skill directory changed
- [ ] Cross-references between `pitfalls/`, `references/`, and SKILL.md all resolve
