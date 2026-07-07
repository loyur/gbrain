# Multi-Target Compile Architecture

> Added 2026-07-07. Default off (shadow mode).

## Why

The compile pipeline was strictly 1 raw → 1 target. A single news article about "高测股份的碳化硅业务" should update both the stock wiki (688556.SH) AND the concept wiki (碳化硅/AI算力), but compile only picked one.

## Architecture: 3-stage LLM-driven

```
raw file
    │
    ▼
Stage 1 ─ Entity Resolution (resolve_multi_targets)
           1× LLM call, identifies all related entities
           Returns: [{kind, target_path, category, confidence}]
    │
    ▼
Stage 2 ─ Per-target Compile (compile_to_target)
           For each target: read existing → analyze → merge → write
           Fully independent, reuses _build_unified_prompt / call_with_fallback
           Idempotency check before each target
```

### Entity types detected

| Type | Description | Target path pattern |
|------|-------------|-------------------|
| `stock` | Individual stock | `个股分析/{code}-{name}.md` |
| `concept` | Concept/industry topic | `{sector_category}/{concept}.md` |
| `sector` | Sector analysis | `{sector_category}/{title}.md` |
| `policy` | Policy topic | `政策/{title}.md` |
| `daily_info` | Catch-all fallback | `每日信息汇总/{date}.md` |

## Files

| File | Purpose |
|------|---------|
| `multi_target.py` | Core orchestration: CompileTarget dataclass, resolve/compile/idempotency |
| `prompts/stages/multi_target_route.md` | Entity recognition LLM prompt (6 types, 9 constraints) |
| `state/multi_target_idempotency.json` | Auto-generated idempotency table (content_hash-based) |

### multi_target.py public API

```python
resolve_multi_targets(raw_path, body, fm, config, compiled_root) -> list[CompileTarget]
compile_to_target(raw_path, body, target, config, compiled_root, dry_run) -> dict
check_compile_idempotent(raw_path, target, idempotency) -> bool
record_compile_idempotent(raw_path, target, idempotency)
load_idempotency() / save_idempotency()
```

## Integration points

| File | Change | 
|------|--------|
| `batch.py:_process_raw_file()` | Multi-target branch inserted after stock merge guard, before existing compile logic. Checks config + env, calls resolve/compile, falls through if ≤1 target. |
| `compile_config.py` | Added `multi_target_enabled: bool = False` field |
| `source_graph.py` | Added `_detect_all_targets()` — returns `list[tuple]` for multi-target (stock from filename/fm/body + concept + category-based) |

**compiler.py**: No changes needed — its `_process_raw_file` delegates to `batch._process_raw_file`, which already has multi-target support.

## Enabling

```bash
# Via environment variable
WIKI_COMPILE_MULTI_TARGET=1 python3 ...

# Via config file — add to wiki_compile.json:
# "multi_target_enabled": true
```

Default is `False`. When enabled, only triggers for `finance` domain.

## Idempotency

Uses a standalone `multi_target_idempotency.json` file at the workspace root. Keyed by raw_path → content_hash + target_path.

- Raw content unchanged + same target compiled → skip
- Raw content changed → re-compile to all targets
- Same raw, new target → only compile new target

## Key constraints (iron-clad)

1. Not override — always read-then-merge
2. Not modify `stock_merge.py` core compile logic (reuses section_merge)
3. Not modify `daily_info_compile.py` (keeps 1:1)
4. All concept sector_category must pass `_domain_category_allowed()` — no illegal directories
5. Max 5 targets per raw (hard-coded in prompt)
6. Only confidence >= medium targets are compiled

## Risk profile

| Risk | Mitigation |
|------|-----------|
| LLM entity hallucination (too many targets) | max_targets=5, confidence gate, allow-list |
| LLM misses entities (too few targets) | Falls through to single-target → same as current behavior |
| Token cost increase | ~1 + N LLM calls per multi-target raw. Typical daily cost ~11¥ for ~100 multi-target raws |
| Cron timeout (2-3x slower per raw) | Single-target path unaffected. Multi-target path only runs when WIKI_COMPILE_MULTI_TARGET=1 |
