---
name: brain-taxonomist
version: 1.0.0
prompt_version: 1
description: |
  Filing gate for ALL brain writes. Consulted before creating any new
  brain page to determine the correct path. Reads the ACTIVE schema pack
  via `gbrain schema show --json` — no hardcoded directory table. Also
  runs periodic taxonomy drift detection via `gbrain schema review-orphans`.
triggers:
  - "where does this brain page go"
  - "file this in the brain"
  - "brain taxonomist"
  - "taxonomy check"
  - "refile brain page"
  - "create brain page"
  - "which directory does this go"
  - "which directory does this page go"
mutating: false
---

# brain-taxonomist

## Purpose

**Gate function:** Before creating ANY new brain page, consult this skill to determine the correct filing path. This prevents misfiling at write time rather than cleaning up drift after the fact.

**Drift function:** Periodic scan for pages that have outgrown their current location.

## Contract

This skill guarantees:
- Every new page is filed at the path determined by the ACTIVE schema pack — never against a hardcoded directory table baked into this skill.
- The decision is reproducible: invoking brain-taxonomist twice on the same content produces the same recommended path.
- Ambiguous cases surface to the user via `skills/ask-user/` rather than silently picking a default.
- Per-source overrides via `--source <id>` are honored — multi-brain users (Persona B) get a different recommendation per source if their packs diverge.
- When no matching `page_types[]` entry exists in the active pack, the skill signals to EIIRP Phase 3 (SCHEMA CHECK) rather than picking the closest-fitting fallback.

## Critical: this skill reads the ACTIVE schema pack as data

`brain-taxonomist` has NO hardcoded directory table. Every decision is
driven by `gbrain schema show --json`. This means:
- A user who runs `gbrain schema use gbrain-recommended` gets the full
  recommended directory set (deal, meeting, concept, project, source,
  daily, personal, civic, original, place, trip, conversation, writing,
  plus all gbrain-base types).
- A user who authored a custom pack via `gbrain schema init` + edit gets
  filing recommendations based on THEIR taxonomy, not gbrain's defaults.
- Per-source overrides (tier 3 in the 7-tier resolution chain) are honored
  when `--source <id>` is passed to brain-taxonomist.

This is the single-source-of-truth principle (D9 from the v0.39 plan-eng-review).

## When to Consult (MANDATORY)

Run the taxonomist check before writing to the brain in these cases:

1. **New brain page** — any `type` (person, company, concept, book, meeting, etc.)
2. **Bulk import** — before committing a batch of new pages
3. **Uncertain filing** — when the primary subject is ambiguous

You do NOT need to consult for:
- Updating an existing page in place (same path)
- Appending to a Timeline section
- Meeting entity propagation to existing pages

## Decision Protocol

### Step 1: Identify primary subject type

Walk these questions in order:
1. Is the primary subject a NAMED PERSON? → person-typed directory
2. Is the primary subject a NAMED ORGANIZATION? → company-typed directory
3. Is it about a TIME-BOUNDED EVENT (meeting, deal, trip)? → temporal-typed directory
4. Is it a REUSABLE MENTAL MODEL? → concept-typed directory
5. Is it RAW MEDIA (article, video, book, PDF)? → media-typed directory
6. Is it BULK SOURCE DATA? → source-typed directory
7. None of the above → consult EIIRP Phase 3 for schema-pack candidate creation.

### Step 2: Look up the directory for that type in the active pack

```bash
gbrain schema show --json | jq '.page_types[] | select(.primitive == "entity")'
```

Each `page_types[]` entry has a `path_prefixes:` array. The first prefix
is the canonical path. If multiple types match (e.g. both `person` and
`founder` exist in the pack with `expert_routing: true`), prefer the more
specific one (the one with the more specific path prefix).

### Step 3: For books — determine sub-category

The `gbrain-recommended` pack treats books as `media/books/<category>/<slug>.md`
where category is one of: psychology, philosophy, spirituality, business,
media-and-society, family-and-divorce, heritage, science, fiction,
biography, arts-and-design. If your active pack has a different scheme,
walk it from `gbrain schema show --json` instead of hardcoding here.

### Step 4: Construct the slug

- kebab-case, descriptive
- no author name unless disambiguation is needed
- match the canonical path prefix exactly (no leading slash)

### Step 5: Validate before writing

- [ ] Path follows the active pack's `page_types[].path_prefixes`
- [ ] Slug is kebab-case, descriptive
- [ ] Frontmatter includes `type:` matching one of the pack's `page_types[].name`
- [ ] Cross-links to related pages are included

If the active pack doesn't have a type for what you're trying to file,
DON'T pick the closest-fitting one. Instead, signal to EIIRP that a new
type is needed and let the schema-pack cathedral handle the proposal flow.

## Integration with Other Skills

- `eiirp` — calls this skill as Phase 2 TAXONOMY for every output in its inventory.
- `ingest` — article/media ingestion consults brain-taxonomist for filing.
- `repo-architecture` — delegates the filing decision to this skill.
- `book-mirror` — after generating a mirror, files it via brain-taxonomist.

## Periodic Drift Detection

```bash
# What pages have no type matching the active pack?
gbrain schema review-orphans --json

# What's the overall health?
gbrain doctor --json | jq '.checks[] | select(.name == "schema_pack_consistency")'
```

When `schema_pack_consistency` warns at >10% untyped, run the EIIRP
Phase 3 SCHEMA CHECK flow to surface candidate types via `schema detect`.

## Output Format

Advisory: a single recommendation block plus a one-line reasoning trail.

```markdown
**File at:** `<directory>/<slug>.md`
**Reasoning:**
- Primary subject: <person|company|concept|...>
- Matched page_type: <name> (primitive: <entity|temporal|concept|media|annotation>)
- Active pack: <pack-name> v<version>
- Source: <source_id>
```

When ambiguous, surface 2 candidates via `skills/ask-user/` rather than
silently choosing.

When the active pack has NO matching type, signal to EIIRP Phase 3
(SCHEMA CHECK) and emit:

```markdown
**No match in active pack `<name>`.**
**Suggested next step:** `gbrain schema detect --source <source_id>` then
`gbrain schema review-candidates`.
```

## Anti-Patterns

- **Hardcoded directory table in this skill.** Every decision goes through
  `gbrain schema show --json`. v0.39+ broke the old hardcoded table on
  purpose so users on `gbrain-recommended` or custom packs get the right
  routing automatically.
- **Picking the closest-fitting type when no type matches.** Closest-fit
  silently degrades user filing. Surface to EIIRP Phase 3 instead.
- **Ignoring `--source <id>` on multi-brain setups.** Per-source overrides
  are tier-3 in the 7-tier resolution chain; missing the flag silently
  uses the brain-wide active pack.
- **Auto-applying a `gbrain schema review-candidates --apply` decision.**
  Even high-confidence suggestions need user approval — this skill is a
  GATE, not an automator.

## Pitfalls (field experience)

### `macraw/` 与 `macwiki/` 是平行目录

> 🔗 **`macraw/`（原始文档）与 `macwiki/`（编译后 wiki）是同级平行目录**，都位于 `~/.hermes/skills/rainevo/memory/` 下。`macraw/` 存放源素材，`macwiki/` 存放 `macraw/` 的 LLM 编译输出。从 macwiki 内引用 raw 源时路径为 `../macraw/<slug>`。
>
> ⚠️ **`macraw/` 本身即代表 raw（原始文档）**，因此 `macraw/` 内部各域目录下**不得再有 `raw/` 子目录**。`macraw/finance/raw/` 是冗余的，正确是 `macraw/finance/`。2026-06-30 主公明确：macraw 的目录名已包含 raw 语义，`raw/` 嵌套是多余结构。

### `macraw/` is not a free-for-all zone

`../macraw/` is a valid media prefix, but the **sub-path under it must still follow the existing index structure**. Do not assume any `../macraw/<category>/<slug>` is acceptable — check whether `<category>` exists in the current index first.

- ✅ General web article → `../macraw/<slug>` (flat, no subcategory)
- ❌ `../macraw/finance/<slug>` if `macraw/finance/` doesn't already exist
- ✅ Sector-level research → `finance/<板块>/券商研报-<板块>` (type: compiled)
- ✅ Finance research report (methodology) → `finance/方法论/<slug>` (under existing index directory, frontmatter type distinguishes raw vs compiled)
- ❌ `finance/research/<slug>` — creates new non-index directory
- ❌ `finance/raw/<板块>/<slug>` — `finance/raw/` is not an index directory

**Rule of thumb:** Before filing any raw source material, search the brain for an existing page with similar content/type to discover the correct prefix chain. Do not invent a new path segment unless you've verified it's already used.

### "按照 index 目录归类放置" — never create new directories

The brain has an established index structure. Before creating ANY new page (including raw sources in `../macraw/` — the parallel raw directory):

1. Search the brain for pages of the same type/content area (`gbrain search "<category>"`)
2. Note the slug pattern of existing pages
3. If no existing page of that type/subject exists, check whether a parent directory already contains similar content
4. Only create a new directory if you've exhausted existing patterns AND confirmed via brain-taxonomist that no active pack prefix matches

**Real-world example (2026-06-30):**
- Content: 华泰金工深度报告「自进化Skill」
- First attempt (❌): `finance/research/ht-self-evolving-skill-2026-05` — created new directory
- Second attempt (❌): `macraw/finance/ht-self-evolving-skill-2026-0527` — invented sub-path under macraw
- Correction attempt (❌): `finance/raw/方法论/ht-self-evolving-skill-2026-0527` — `raw/` is not an index directory either
- Correct (✅): `finance/方法论/ht-self-evolving-skill-2026-05` — filed under existing `finance/方法论/` directory, frontmatter type distinguishes raw source from compiled analysis

> ⚠️ **The existence of a directory on disk does NOT make it index-compliant.** `finance/raw/` was created during a prior correction but is not listed in the `finance/` index. Verify destinations against the actual directory listing (`ls ~/macwiki/finance/`), not against what exists or what a skill table lists.

### ❌ The layered violation trap — fixing one violation often reveals another

**Symptom (2026-06-30 实战):** A directory audit was triggered because `finance/research/` was found to be non-index. The agent moved the file to `finance/raw/方法论/` — only to be told `finance/raw/` is also non-index. Then moved the file up to `macraw/` (inside macwiki) — only to be told `macraw/` itself should be a sibling of `macwiki`, not a subdirectory. Three rounds of correction for one misfile.

**Root cause:** Directory violations are often layered. Fixing the most visible violation by moving to a directory that merely exists on disk without verifying the destination against the actual index.

**Prevention (mandatory when correcting a misfile):**

1. **Fix one level, then re-scan from the top.** After moving a file out of a non-index directory, list the parent directory and verify every subdirectory matches the index.
2. **Verify the destination against the actual index listing** (`ls ~/macwiki/`), not against what exists or what a skill table says.
3. **Check macraw/ separately:** `macraw/` is a peer of `macwiki/`, not a subdirectory.
4. **Delete empty source directories** immediately after moving files.
5. **Don't assume skill table examples are correct** if the skill hasn't been updated to the parallel layout.

**The fix:** After every corrective move, re-list the top-level directory and verify every entry against the index. A single pass is insufficient — violations cascade.

### Different content types → different raw storage locations

| Content type | Location | Type |
|---|---|---|
| General web article / browser-harness | `../macraw/<slug>` | `media` |
| Finance sector research report (研报) | `finance/<板块>/券商研报-<板块>` | `compiled` |
| Individual stock research | `finance/个股分析/<ts_code>-<name>` | `compiled` or `stock_wiki` |
| Quantitative methodology research | `finance/方法论/<slug>` | `compiled` or `media` (frontmatter distinguishes) |
| Daily info summary | `finance/每日信息汇总/<date>` | `compiled` |

> ⚠️ **Do NOT use `finance/raw/` or `finance/research/`** — these are not index-compliant directories. The raw-vs-compiled distinction is a frontmatter `type` attribute, not a directory path.

This list is illustrative — always verify against the existing index by searching first.

## Hard Rules

- **Never hardcode a directory table in this skill.** Every decision goes
  through `gbrain schema show --json`. The active pack is canonical.
- **Per-source flag is first-class.** Pass `--source <id>` to every CLI
  call when working with a non-default source.
- **Confidence-floor honor.** EIIRP's Phase 3 produces suggestions with
  confidence < 0.6 that brain-taxonomist must surface to the user rather
  than auto-apply. Don't silently promote a low-confidence schema delta.

## Changelog

### v1.0.0 — gbrain v0.39.0.0
- Initial port from upstream OpenClaw. Genericized — no references to
  private fork names per CLAUDE.md privacy rules.
- Hardcoded directory table REMOVED. Every decision now reads the active
  schema pack via `gbrain schema show --json`. Single source of truth.
- Book taxonomy moved from skill-text to the `gbrain-recommended` pack's
  media/books/ branch (see `src/core/schema-pack/base/gbrain-recommended.yaml`).
- `--source <id>` propagation documented for multi-brain users (Persona B).
