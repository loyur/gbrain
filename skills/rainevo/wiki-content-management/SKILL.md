---
name: wiki-content-management
description: Rainevo Wiki content lifecycle — compile pipeline architecture, prompt template management, category reclassification, cross-domain moves, and template audit.
domain: rainevo
triggers:
  - wiki reclassify
  - recompile wiki
  - wiki category
  - compile prompt
  - V3 template
  - wiki audit
  - system运维 WI
---

# Wiki Content Management

Rainevo's Wiki compilation uses a **two-layer prompt system** — not the `templates/` directory. Understanding this architecture is critical before modifying any wiki component.

## Compile Pipeline Architecture

```
_load_prompt(domain, category)
  → reads prompts/{domain}.md         (domain-level base, e.g. prompts/finance.md)
  + overlays prompts/{domain}/{category}.md  (category-specific, e.g. prompts/finance/个股分析.md)
  → merged prompt sent to LLM via call_with_fallback()
```

### Key Distinction

| Path | Purpose | Used by Code? |
|------|---------|--------------|
| `prompts/{domain}.md` | Domain-level base prompt | ✅ Yes — `_load_prompt()` |
| `prompts/{domain}/{category}.md` | Category-level overlay | ✅ Yes — merged on top of domain |
| `templates/stock_analysis.md` | Human-readable V3 reference | ❌ **Never** — zero Python references |

**⚠️ Critical: `templates/` is NOT wired into the compile pipeline.** Modifying it has zero effect on actual wiki output. To change output format, modify `prompts/finance/个股分析.md` directly.

## Category Prompt Management

### Creating a New Category Prompt
1. Ensure a compiled directory exists under `{domain}/compiled/{category}/`
2. Create `prompts/{domain}/{category}.md` with format:
   ```
   ## 目录模板：{category}
   - {category-specific rules, 3-6 lines}
   ```
3. Reference existing similar prompts for style (4-line stubs like `prompts/finance/小作文.md` or full V3 like `prompts/finance/个股分析.md`)

### Deleting a Category
1. Delete compiled directory: `rm -rf {domain}/compiled/{category}/`
2. Delete prompt: `rm prompts/{domain}/{category}.md`
3. Reclassify any content into other appropriate categories
4. Remove corresponding raw directory if applicable

### Changing Output Structure (e.g., switch to V3)
1. **Update `prompts/{domain}.md`** — Change hardcoded section requirements to defer to category overlay:
   ```
   - 3. **输出结构以类别覆盖层（下方）指定的格式为准**。如果覆盖层定义了完整章节结构，严格按照覆盖层输出；若无覆盖层或覆盖层未指定输出格式，使用通用结构：
   ```
2. **Update `prompts/{domain}/{category}.md`** — Replace the output format section with the new template structure
3. **Keep 个股分析 V3 template as `templates/stock_analysis.md`** — human reference only

## Content Reclassification

When moving files between domains/categories:

1. **Identify** all files in source category(ies)
2. **Map** each file to target category based on content topic
3. **Copy** files to target directory (do NOT use `git mv` — `cp` + `git rm` is more reliable)
4. **Handle conflicts**: If target file already exists, compare content and keep the newer/more complete one
5. **Clean up**: Delete source directory, remove prompt, update raw references
6. **Verify**: Check destination directory file counts add up

### Cross-Domain Move Pattern (e.g., finance → AI)
```
cp {src} ~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/{target}/
delete_prompt("finance/{category}")
git rm -r finance/compiled/{category}/
git add ai/compiled/{category}/*
```

## Template Audit

To audit whether all compiled directories have matching prompts:

```bash
# List all compiled directories
ls -1d {domain}/compiled/*/

# List all prompts
ls -1 prompts/{domain}/*.md

# Find gaps (directories without prompts)
comm -23 <(ls -1d {domain}/compiled/*/ | sed 's/.*\///' | sort) <(ls -1 prompts/{domain}/*.md | sed 's/.*\///' | sed 's/\.md$//' | sort)
```

## 个股分析 V3 Template Structure

The canonical stock output format (as defined in `prompts/finance/个股分析.md`):

```
# {股票名称}（{股票代码}）Wiki
## 一、这家公司靠什么赚钱？
### 核心业务（当前）
### 业务定位
## 二、现在赚得怎么样？
### 已确认财务数据
### 业绩解读
## 三、未来增长点在哪？确定性如何？
### 🔥 增长点 N / 已确认事件 / 弹性预测 / 确定性评级
## 四、有什么风险？严重程度？
### 🔴🟡🟢 风险分级 + 缓释措施
## 五、现在值得关注吗？为什么？
### 核心矛盾 / 支持理由 / 警惕点 / 一句话总结
## 附录：关键验证点
### 来源锚点 / 冲突与待核实 / 板块归类
```

## Pitfalls

- **Don't edit `templates/` expecting pipeline changes** — it's human-only reference
- **After cross-domain moves, fix frontmatter `domain` field** in relocated files
- **Don't batch-recompile after template changes** unless user asks — "后续自动编译更新就行"
- **macOS provenance attribute** can block `mv`/`cp`/`rm` — use `xattr -d com.apple.provenance` first
- **Domain base prompt must defer to overlay** when hardcoded sections conflict with category-specific structure
