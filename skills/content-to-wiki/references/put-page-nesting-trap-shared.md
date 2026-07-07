# Shared Trap: put_page(slug="macraw/...") path nesting

> **Cross-skill trap.** This document is the canonical reference for a recurring bug where `put_page` writes macraw files to the wrong physical location. All skills that touch macraw must link to this.

## The Bug

```python
mcp_rainevo_put_page(slug="macraw/finance/report-xxx.md", content="...")
```

- ✅ DB record is correct
- ❌ Filesystem lands at `macwiki/macraw/finance/report-xxx.md` (nested)

## Root Cause

gbrain's default source has `local_path = ~/.hermes/skills/rainevo/memory/macwiki`. The slug is resolved **relative to that root**. A slug starting with `macraw/` becomes a subdirectory of macwiki, not a sibling.

## Why It Keeps Coming Back

1. The trap looks harmless — DB queries still find the page, so LLM agents report "success".
2. The validation `ls macwiki/macraw/ && echo '⚠️ nested'` isn't run by default.
3. **2026-07-07 persistent root cause (now fixed, but keep the guard):** The bug had a multi-file surface — the "preferred method" in Step 3 showed `put_page(slug="macraw/...")`, AND the "fallback" section separately showed `gbrain capture --slug macraw/...`. Fixing one path left another open. The systematic fix required: (a) replace put_page with write_file in the primary method, (b) replace gbrain capture macraw/ with cp to physical path in the fallback, (c) add 🔴 inline warnings in both locations, (d) validate ALL skills that reference macraw for similar code examples. The fix is never done until you grep every file.

## Correct Pattern — Use write_file, Not put_page

For **raw** content (macraw):

```python
# WRONG — nests to macwiki/macraw/
mcp_rainevo_put_page(slug="macraw/finance/report-xxx.md", ...)
# ALSO WRONG — same issue through CLI
gbrain capture --slug "macraw/xxx" ...

# RIGHT — direct filesystem write to the real macraw root
write_file(
    path="~/.hermes/skills/rainevo/memory/macraw/finance/macro-research/report-xxx.md",
    content="..."
)
```

Physical macraw root: `~/.hermes/skills/rainevo/memory/macraw/` (sibling of `macwiki/`, not inside it).

For **compiled** content (macwiki), slug relative to macwiki is fine — just **don't prefix with `macraw/`** or `macwiki/`:

```python
# WRONG
put_page(slug="macraw/finance/个股分析/688556.SH-高测股份", ...)
put_page(slug="macwiki/reading/人文历史/xxx", ...)  # also wrong — nests to macwiki/macwiki/...

# RIGHT
put_page(slug="finance/个股分析/688556.SH-高测股份", ...)
put_page(slug="reading/人文历史/xxx", ...)
```

## Detection / Cleanup

```bash
# Check for illegal nesting
ls ~/.hermes/skills/rainevo/memory/macwiki/macraw/ 2>/dev/null \
  && echo '⚠️ nesting present — cleanup needed' \
  || echo '✅ clean'

# Also check for macwiki/macwiki/ nesting (second-order variant)
ls ~/.hermes/skills/rainevo/memory/macwiki/macwiki/ 2>/dev/null \
  && echo '⚠️ macwiki/macwiki/ nesting present (put_page slug="macwiki/...")' \
  || echo '✅ no macwiki nesting'
```

If found, move files to the correct sibling directory and `rm -rf` the nested directory.

## Skills That Must Comply

| Skill | Status | Notes |
|---|---|---|
| `content-to-wiki` | ✅ clean (2026-07-07) | Primary method → write_file; fallback → cp; last remaining `gbrain capture --slug macraw/...` purged in 2026-07-07 session |
| `fxbaogao-research` | ✅ clean (2026-07-07) | Step 3 → write_file with 🔴 warning linking to this doc |
| `daily-reading-note` | ✅ clean (2026-07-07) | Uses write_file/cat directly to filesystem; has corrective warning; no put_page(macraw/...) code examples |
| `news-data-ingest` | ✅ clean (2026-07-07) | References macraw paths only as routing guidance (which path to take, not how to write). No put_page code examples with macraw slugs. |
| `rainevo/gbrain/skills/ingest` | ✅ clean (2026-07-07) | Macraw slug references are naming conventions (what slug format to use) and pitfalls (Chinese slug bug). No put_page code examples with macraw slugs. |

## Systematic fix checklist (for future recurrence)

When this trap recurs, don't just fix the one file. Run the full sweep:

1. `grep -rn "put_page.*macraw\|capture.*--slug.*macraw" ~/.hermes/skills/` — find ALL instances
2. Categorize each: (a) code example that must change, (b) warning/pitfall to preserve, (c) naming convention reference (keep but add context), (d) reference doc describing the bug (leave as-is)
3. For type (a): replace put_page/capture with `write_file` to physical path, add 🔴 inline warning with link to this doc
4. Update the compliance table above after each fix
5. `grep -rn "write_file.*macraw/"` to verify no write_file uses `macraw/` as a relative slug instead of absolute physical path

## History

- **2026-07-03**: First documented. 4 reading/finance files found in nested path.
- **2026-07-07 (morning)**: Recurred. 9 research reports written by fxbaogao-research landed in `macwiki/macraw/finance/`. Root cause: fxbaogao-research copied the bad `put_page(slug="macraw/...")` pattern. Files moved to `macraw/finance/macro-research/`, `macwiki/macraw/` deleted.
- **2026-07-07 (systematic audit)**: Full skill-library sweep. Found and fixed the final remaining `gbrain capture --slug macraw/...` example in content-to-wiki's fallback section. Verified all 5 listed skills — all ✅ clean. Updated compliance table. Added ``macwiki/macwiki/`` detection command. Added systematic fix checklist to prevent single-file-patch recurrence.

## How to link to this doc from another skill

In any skill's SKILL.md, add a Pitfall entry:

```markdown
> 🔴 **跨 skill 共享陷阱**：完整根因、历史复发记录、所有受影响 skill 清单见 `content-to-wiki` skill 的 `references/put-page-nesting-trap-shared.md`。所有写 macraw 的 skill 必须遵守：**raw 用 `write_file`，不用 `put_page`**。
```

Example: fxbaogao-research/SKILL.md Step 3 uses this exact pattern.
