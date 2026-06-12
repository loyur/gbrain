# Wiki Compile Prompt Architecture

## Two-Layer Prompt System

The compile pipeline uses `_load_prompt(domain, category)` in `normalizers.py`:

```python
def _load_prompt(domain, category=None):
    prompt_root = Path(__file__).with_name("prompts")
    prompt_path = prompt_root / f"{domain}.md"
    prompt = prompt_path.read_text(encoding="utf-8")
    overlay_name = _prompt_overlay_name(category)
    if not overlay_name:
        return prompt
    overlay_path = prompt_root / domain / f"{overlay_name}.md"
    if not overlay_path.exists():
        return prompt
    overlay = overlay_path.read_text(encoding="utf-8").strip()
    return f"{prompt.rstrip()}\n\n{overlay}\n"
```

The full pipeline call:
```python
# In _build_unified_prompt() (normalizers.py:188)
template = _load_prompt(domain, category)
# Then safe-substitute: {title}, {category}, {raw_content}, {sources},
#                        {manual_notes}, {analysis}, {股票名称}, {股票代码}, {today_date}
```

## Prompt File Locations

```
prompts/
├── ai.md                    # AI domain base (generic, defers to overlay)
├── ai/
│   ├── 技能模块.md
│   ├── 系统架构.md
│   ├── 系统运维.md          # 22 category overlays
│   └── ... (22 more)
├── finance.md               # Finance domain base (generic, defers to overlay)
├── finance/
│   ├── 个股分析.md          # V3 template (134 lines, full structure)
│   ├── AI算力.md
│   ├── 小作文.md            # 6-line stub
│   ├── 政策.md              # Newly added
│   └── ... (17 more)
└── reading.md               # Reading domain base
```

## Render Flow

`_build_unified_prompt()` calls `_safe_substitute()` on domain+category merged text. Placeholders are replaced only if known keys exist; unmatched `{placeholders}` (e.g. `{一句话定位}` in V3 template) are left as-is for the LLM to interpret.

Domain base prompt (`prompts/finance.md`) includes:
- Role definition ("你是 Finance Wiki 编译器")
- Source/reference fields: `{sources}`, `{manual_notes}`, `{raw_content}`, `{analysis}`

## Stock Compilation Flow

```
raw/*.md → stock_merge.py → prompt → call_with_fallback() → LLM output → _render_generated() → compiled output
```

The stock-specific compilation (via `stock_merge.py`) sends its own structured prompt with:
- Stock name/code
- Raw content excerpts
- Cross-link lines
- Manual notes
