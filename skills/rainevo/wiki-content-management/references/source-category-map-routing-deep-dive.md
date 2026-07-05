# source_category_map Routing Deep Dive (2026-07-05)

## Background

知识星球 (ZSXQ) source files were being hard-routed to `每日信息汇总/` compiled category, producing 159 incorrect standalone .md files. Root cause: `config/wiki_classification.yaml` had `知识星球: "每日信息汇总"` in `finance.source_category_map`, which is a **strong mapping** that bypasses content-based classification.

## The Priority Chain

`_resolve_category()` (`normalizers.py:1098`) has this priority chain:

```
1. CLI --category parameter                → normalize and return
2. frontmatter ['category'] field          → normalize and return (or pending)
3. _finance_raw_parent_category():
   a) source_special (stock tokens check)
   b) source_category_map                  ← STRONG MAP: hit = return
   c) config.categories direct match       ← dir name happens to be legal category
   d) category_aliases
4. concept_candidate                       ← keyword-based concept matching
5. infer_category                          ← content-based keyword fallback
6. FINANCE_PENDING_CATEGORY ("__pending__") → no-write, no-error
```

## Why source_category_map is "Strong"

When `_finance_raw_parent_category()` hits a `source_category_map` entry, `_resolve_category()` handles it specially at lines 1154-1177:

```python
parent_category = _finance_raw_parent_category(...)
if parent_category:
    if parent_category in FINANCE_PATH_STRICT_CATEGORIES:  # {"交易规则","系统运维"}
        return parent_category                            # immediate return
    parent_is_concept_category = bool(finance_subcategories().get(parent_category))
    if parent_subcategory or not parent_is_concept_category:
        return parent_category  # ← non-concept categories return HERE, skip infer_category
```

**Key insight**: non-concept categories (like 每日信息汇总, which has no `concept_wikis` subcategories) hit `not parent_is_concept_category = True` and **immediately return**. `infer_category()` is never called. The file's content (stock codes, industry keywords) plays no role in classification.

## Two-Tier Routing

There are TWO independent routing decision points:

| Tier | Role | Location | Config |
|------|------|----------|--------|
| **Ingestion** | Decides which raw dir a file goes to | `scripts/postcrawl_refine.py` | `ROUTING_MATRIX` (lines 54-65) |
| **Compilation** | Decides which compiled category the raw maps to | `normalizers.py:_resolve_category()` | `wiki_classification.yaml` `source_category_map` |

### Ingestion Routing (postcrawl_refine.py)

```python
ROUTING_MATRIX = [
    ({"zsxq"}, {"宏观经济", "市场热点", "行业资讯", "政策宏观", "金融"}, "宏观研究"),
    ({"zsxq"}, {"个股分析"}, "个股分析"),
    ({"zsxq"}, set(), "每日信息汇总"),          # fallback for zsxq
    ...
]
```

Lines 373-375 add a further fallback:
```python
if "zsxq" in source or "知识星球" in source:
    return "每日信息汇总"
```

## The Fix

### YAML change (commit `c972d66a`)

```yaml
# BEFORE:
    知识星球: "每日信息汇总"

# AFTER:
    # 知识星球: 不硬映射，走 LLM 分类路由（2026-07-05 修复）
```

Plus added explicit mapping for the daily-info raw dir:
```yaml
    # 2026-07-05 修复: 每日信息汇总下的 raw 文件不应被 LLM 路由或其他 fallback
    # 误判为散户情绪; 加上显式映射, 确保 _finance_raw_parent_category 能直接命中。
    每日信息汇总: "每日信息汇总"
```

### Remaining issue

`postcrawl_refine.py` still routes unclassified zsxq→`每日信息汇总/` raw dir (line 61, line 373-375). When a zsxq raw file lands in `每日信息汇总/` raw dir, the compile pipeline hits `每日信息汇总: "每日信息汇总"` in source_category_map and maps it back to 每日信息汇总 category. This means:

- **zsxq files that postcrawl_refine classifies as 宏观研究 or 个股分析** → correctly routed to those raw dirs → correctly compiled (via `每日信息汇总` not hitting those raw dirs... actually via those raw dirs being assigned)
- **zsxq files that postcrawl_refine cannot classify** → routed to `每日信息汇总/` raw dir → compiled as `每日信息汇总` via the new strong mapping

For truly content-based LLM routing of unclassified zsxq files, `postcrawl_refine.py` would also need to be updated to NOT route them to `每日信息汇总/` raw dir, keeping them in a raw dir without a source_category_map entry.

## Verification

After the fix:
1. Check no zsxq entry in source_category_map: `get_classification_rules().finance_source_category_map()` should not contain `"知识星球"`
2. Check a zsxq raw file's _resolve_category result returns empty parent → goes to infer_category
3. Confirm compiled 每日信息汇总/ only has YYYY-MM-DD.md files (13 files, not 172)

## Key Files Referenced

| File | Role |
|------|------|
| `config/wiki_classification.yaml` | Classification rules + source_category_map |
| `skills/rainevo/wiki_manager/classification.py:100-135` | ClassificationRules hot-reload class |
| `skills/rainevo/wiki_manager/normalizers.py:1098-1203` | `_resolve_category()` priority chain |
| `skills/rainevo/wiki_manager/normalizers.py:1014-1058` | `_finance_raw_parent_category()` with source_category_map |
| `scripts/postcrawl_refine.py:54-65` | Ingestion ROUTING_MATRIX |
| `scripts/postcrawl_refine.py:373-375` | zsxq fallback routing |
