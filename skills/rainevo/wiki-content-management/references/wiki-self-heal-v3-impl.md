# wiki self_heal v3 Implementation Reference

> Generated: 2026-07-07
> Status: ✅ Running (09:00 full, 21:00 incremental)

## Scripts

| File | Purpose |
|------|---------|
| `~/.hermes/scripts/cron/wiki_self_heal.py` | Core self-heal script (no_agent, Python) |
| `~/.hermes/scripts/cron/no_agent/wiki-self-heal-morning.sh` | Morning cron wrapper (`--mode=full`) |
| `~/.hermes/scripts/cron/no_agent/wiki-self-heal-evening.sh` | Evening cron wrapper (`--mode=incremental`) |

## Cron Jobs

| Time | job_id | Name |
|------|--------|------|
| 09:00 | `b401d9e448e6` | macwiki 自愈-早间 (09:00 full) |
| 21:00 | `c1d21faa467a` | macwiki 自愈-晚间 (21:00 incremental) |

## 4 Steps

1. **Directory compliance** — compares actual subdirs vs index.md wiki declarations. Creates missing dirs, reports extra (known legacy `ai-computing` silently skipped).
2. **Classification alignment** — checks `category` frontmatter vs directory name. Fixes mismatches (read→change category field→write, one write per file).
3. **Filename compliance** — checks daily info pages against `YYYY-MM-DD[_A]` pattern, stock analysis pages for code prefix.
4. **Daily info pollution fix** — reuses `_filter_forbidden_sections()` from daily_info_compile.py to strip 板块归类/免责声明/dup END markers, then `split_large_page()` for oversized pages.

## Key Design Decisions

- **no_agent** instead of `hermes --profile xuanwu chat` — deterministic fix is faster ( <60s ), cheaper (zero LLM tokens), and more reliable
- **1 script 4 steps** instead of 6-component pipeline — simpler to maintain, no inter-module orchestration needed
- **No 06:30 patrol** — user explicitly said "不需要6:30跑多一趟"
- **No dry-run in Phase 1** — user said "不要dry-run了，直接落地"
- **All file operations are read→modify→write-once** — 铁律 ②+③ enforced at script level

## Historical Context

Prior to 2026-07-07, the system had:
- `wiki-health-patrol` at 06:30 (read-only structural check) — **removed**
- `macwiki-patrol-morning` at 09:00 (agent dispatch) — **removed**  
- `macwiki-patrol-evening` at 21:00 (agent dispatch) — **removed**
- All replaced with the 2 self-heal cron jobs above.

## Important Pitfalls Encountered During Implementation

1. **index.md parsing**: The `extract_categories_from_index` function must use wikilink format `[[目录名/|]]`, not generic string splitting — first attempt created 108 garbage directories that had to be manually cleaned up.
2. **Import path for daily_info_compile**: When running from `scripts/cron/`, the `skills.rainevo.wiki_manager` module needs `sys.path.insert(0, str(HERMES_HOME))` before importing — the default cwd-based resolution won't find it.
3. **Function name mismatch**: The committed version of `daily_info_compile.py` has `_filter_forbidden_sections()` and `split_large_page()`, NOT `_check_page_volume()` (which was renamed during development). Always verify the exact function name with `grep -n "^def "` before importing.
4. **Garbage directory creation from bad parser**: If the index parser returns garbage strings, running the directory compliance step will create those garbage strings as actual directories on disk. Always validate the parser output first with `--dry-run` (or in practice, clean up manually).
