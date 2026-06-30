---
name: repo-architecture
version: 1.0.0
description: |
  Where new brain files go. Decision protocol for filing brain pages by primary
  subject, not by format or source. Reference for all brain-writing skills.
triggers:
  - "where does this go"
  - "filing rules"
  - "create new page"
  - "which directory"
tools:
  - search
  - get_page
  - list_pages
mutating: false
---

# Repo Architecture — Filing Rules

> **Full filing rules:** See `skills/_brain-filing-rules.md`
>
> **Cardinal rule (2026-06-30, 主公两次纠正):**
> **FOLLOW existing index directory structure. Do NOT create new directories.**
> This applies to ALL prefixes including `macraw/`, `finance/`, `reading/`, `wiki/`.
> Check the schema pack's `path_prefixes` first; search for similar existing pages before choosing a slug.

## Contract

This skill guarantees:
- Every new page is filed by primary subject (not format, not source)
- The decision protocol is followed for ambiguous cases
- Common misfiling patterns are caught
- **New directories are NOT created** — pages must land under existing index directories

## Phases

### Phase 0: Directory Discovery (MANDATORY — before picking any slug)

Before choosing where to file, determine what directories already exist:

1. **Check schema pack path_prefixes**: `gbrain schema explain-type <type>` to see valid prefixes for the page type
2. **Search for similar pages**: `gbrain query "topic"` or `gbrain search "topic"` to find existing sibling pages
3. **List existing top-level directories**: `gbrain list-pages --sort slug --limit 100` to see the shape of existing directories
4. **Consult index pages**: If a domain has an index (e.g. `finance/index`), read it to understand the directory layout

### Phase 1: Identify the primary subject

What would you search for to find this page?

### Phase 2: Walk the decision tree — using EXISTING directories only

**General brain (non-finance):**
- About a person → `people/{name-slug}.md`
- About a company → `companies/{name-slug}.md`
- A reusable concept/framework → `concepts/{slug}.md`
- An original idea → `originals/{slug}.md`
- A meeting → `meetings/{slug}.md`
- Raw source article → `macraw/{topic}/{slug}.md`
- Reading notes → `reading/{category}/{slug}.md`

**Finance domain (existing directory structure — do NOT deviate):**

| Directory | For | Example |
|---|---|---|
| `finance/个股分析/` | Individual stock analysis wiki | `finance/个股分析/300136.sz-信维通信` |
| `finance/方法论/` | Methodology/research/framework docs | `finance/方法论/评分体系方法论` |
| `finance/新能源/` | New energy sector research | `finance/新能源/券商研报-新能源` |
| `finance/ai算力/` | AI/computing concept | `finance/ai算力/procedure-三策略决策反馈闭环` |
| `finance/金融地产/` | Finance & real estate | `finance/金融地产/保险` |
| `finance/每日信息汇总/` | Daily info compilation | `finance/每日信息汇总/2026-06-25` |
| `finance/周期行业/` | Cyclical sector | `finance/周期行业/化工` |
| `finance/raw/方法论/` | Raw source for methodology | `finance/raw/方法论/评分体系方法论.from_sources` |

**Raw source articles go under `macraw/` or `finance/raw/` (must also follow index):**
- `macraw/browser-harness-2026-06-29` (generic tech article)
- `finance/raw/方法论/ht-self-evolving-skill-2026-0527` (finance methodology raw)

### Phase 3: Cross-link

Link from related directories.

### Phase 4: Check notability

See `skills/conventions/quality.md` notability gate.

## Pitfalls

### ❌ Creating new directories (2026-06-30 主公两次纠正)

**Symptom**: slug like `finance/research/ht-self-evolving-skill-2026-05` or `macraw/finance/ht-self-evolving-skill-2026-0527`.

**Root cause**: The user's brain has a fixed index — the directory tree IS the taxonomy. New directories that don't match the index break navigation, wikilinks, and schema pack type association.

**Prevention**:
1. Before creating any page, run Phase 0 directory discovery
2. If no existing directory matches the content, check the schema pack `path_prefixes` — the page type determines valid paths
3. Only create a new directory if the page type's `path_prefixes` explicitly allows it AND it doesn't collide with existing structure
4. When in doubt (e.g. a methodology research report that doesn't fit a sector), look for analogous content: existing research-type pages use `finance/方法论/` or `finance/raw/方法论/` or `macraw/`

**Examples of correct vs incorrect filing from 2026-06-30 session:**
| Content type | ❌ Wrong | ✅ Correct |
|---|---|---|
| 华泰金工方法论研报 | `finance/research/...` (new dir) | `finance/raw/方法论/...` (existing `finance/raw/方法论/`) |
| Same article retry | `macraw/finance/...` (new macraw subdir) | Ditto |

### ❌ Filing by format or source alone

- "It's a PDF so it goes in sources/" — WRONG; file by subject
- "It came from WeChat so it goes in macraw/" — WRONG; add the subject prefix too

### ❌ Skipping slug collision check

Always run `gbrain query "existing pages like <slug>"` before creating — two pages on the same topic confuse retrieval.

## Output Format

Advisory: "File this at `{existing_directory}/{slug}.md` because the primary subject is {reason}."

## Anti-Patterns

- Creating pages without checking existing directory structure
- Filing by format ("it's a PDF so it goes in sources/")
- Filing by source ("it came from email so it goes in sources/")
- Creating pages without checking if one already exists
- Using `sources/` for anything except raw data dumps
- **Creating new top-level directories** — the index IS the taxonomy
