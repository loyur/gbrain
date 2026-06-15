# Duplicate Function/Class Definition Review

> Session: 2026-06-15 白虎审查 `~/.hermes/` 发现 `compiler.py` 中 `_compile_plan_source_info` 被定义 4 次，`stock_merge.py` 中 `_append_stock_concept_targets` 被定义 2 次。

## Why This Matters

Python allows defining the same function/class multiple times — the **last definition wins** at runtime. Earlier duplicates become dead code that:
- Passes linters (no syntax error)
- May cause subtle bugs if a caller expects the earlier signature
- Bloats the file and confuses readers
- Often originates from merge/rebase conflicts where both versions were kept

## Quick Check

```bash
# Find all unique function names that appear more than once
grep -n '^def \|^class ' <file>.py | sort | uniq -d
```

## Common Root Causes

| Cause | Pattern |
|---|---|
| Merge conflict (both sides kept) | Two identical or near-identical `def` blocks with 0-5 lines difference |
| Rebase artifact | Same function re-added at EOF during rebase |
| Copy-paste during refactor | Old version not deleted when new version was added elsewhere |
| Accidental redefinition | Author added a new version but forgot to remove the old one |

## This Session's Case

In `compiler.py` (before fix):
- Line 499: `_compile_plan_source_info` — simple version (no stock code logic)
- Line 553: `_compile_plan_source_info` — identical to line 499 (rebate artifact)
- Line 712: `_compile_plan_source_info` — evolved version with stock/priority/concept logic
- Line 1350: `_compile_plan_source_info` — final version with reportish/ETF/strong-concept

The call site at line 1041 only ever used the last definition (line 1350). Lines 499, 553, 712 were dead code from incremental edits.

## Fix

```bash
# Bottom-to-top deletion to avoid line number shifts
sed -i '' '499,550d' compiler.py   # Delete Block 1 (first dead copy)
sed -i '' '553,604d' compiler.py   # Delete Block 2 (second dead copy)
sed -i '' '712,798d' compiler.py   # Delete Block 3 (third dead copy)
```

After fix, verify:
```bash
grep -n '_compile_plan_source_info' compiler.py | grep 'def '
# Should show exactly 1 definition + the call site(s)
```
