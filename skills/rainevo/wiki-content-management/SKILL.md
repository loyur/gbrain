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

- `references/daily-info-template-drift-2026-06-15.md` — 06-07 → 06-15 模板漂移案例研究（系统化 prompt drift 的实测样本：硬编码 `SYSTEM_PROMPT` + ``` code fence 包裹 + `PRESERVED_APPEND_HEADINGS` 跨编译污染，含结构 gate 脚本与回归预防清单）
- 个股分析 V3 Template Structure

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

## Incremental Compile Router (Cron)

The cron system runs `scripts/wiki_compile_router.py` on fixed windows (01:20, 05:20, 09:20, 13:20, 17:20, 21:20) plus a full-route at 22:20. The router scans raw files, classifies by difficulty (top 10% → 玄武 DeepSeek "high" tier, rest → Xunfei parallel tier), then runs bounded `wiki_manager compile` subprocesses.

### wiki_manager compile Return Codes

| Code | Meaning | Cron Impact |
|------|---------|-------------|
| 0 | All success | ✅ No issue |
| 1 | **Quality/size gate SOFT failure** — compilation completed but quality score too low or output oversized | ✅ Non-fatal (fixed 2026-06-13) |
| 124 | Timeout | ❌ Hard failure |
| 125 | Compile crashed | ❌ Hard failure |
| 126/127 | System error | ❌ Hard failure |

**Key fix (2026-06-13):** The router previously required all sub-compiles to return `0`, so any quality-gate warning (score < threshold) or size-gate failure (file > limit) caused the entire cron job to report `failed`. Changed `ok` computation to explicitly allow only expected route outcomes `{0, 1}`; timeouts, wrapper crashes, missing return codes, and unknown exit codes remain fatal.

### Debugging Failed Wiki Compile Cron Jobs

1. **The `no_agent` log is often empty** — the cron wrapper redirects output to `logs/wiki_compile_router_cron.log` via `>>` append. Check there for the JSON output with per-domain `returncode`, `stdout_tail`, `stderr_tail`.
2. **Read the tail of `wiki_compile_router_cron.log`** — look for `"ok": false` and scan the `results` array for `returncode != 0` entries.
3. **`returncode=1` in results** = quality/size gate issues (non-fatal after fix); check `stderr_tail` for warnings like `quality check failed score=33`.
4. **`returncode=124`** = timeout; reduce `--max-jobs` or `--workers` for the affected tier.
5. **All windows share the same command** — the cron wrapper scripts are identical across time windows; a failure in one window is not window-specific.

### review_gate.sh False Positives

When intentionally changing behavior (e.g., relaxing exit code checks), the automated reviewer (Codex/白虎) may flag it as "behavior regression" — it lacks business context about return code semantics. This is a known false positive pattern; document the rationale in the commit message and proceed if the change is verified correct.

## Pitfalls

- **Don't edit `templates/` expecting pipeline changes** — it's human-only reference
- **After cross-domain moves, fix frontmatter `domain` field** in relocated files
- **Don't batch-recompile after template changes** unless user asks — "后续自动编译更新就行"
- **macOS provenance attribute** can block `mv`/`cp`/`rm` — use `xattr -d com.apple.provenance` first
- **Domain base prompt must defer to overlay** when hardcoded sections conflict with category-specific structure
- **Cron `no_agent` log empty for wiki compile** — actual output goes to `logs/wiki_compile_router_cron.log`, not the per-job `no_agent` log file
- **review_gate flags intentional behavior changes as regression** — document rationale and override when verified correct

### Hardcoded `SYSTEM_PROMPT` drift pitfall (2026-06-15 case)

`daily_info_compile.py:989-1053` is a **hardcoded `SYSTEM_PROMPT` string** — NOT a file in `prompts/finance/每日信息汇总.md`. This bypasses the documented two-layer overlay system. Symptoms seen in 06-15 file:

- LLM treats the example template (wrapped in ``` ``` ``` code fence) as **literal output**, so the file is wrapped in ``` ``` ``` fences
- LLM obediently emits `## 板块归类` / `## 摘要` / `## 关键信息` / `## 来源锚点` / `免责声明` because the example template asks for them
- LLM emits 16 chapters (一到十六) instead of 10 because prompt says "编号按前文递增" with no upper bound
- Drift compounds: 06-07 (clean) → 06-10 first wrap appears → 06-13 onwards has forbidden sections → 06-15 has all of them

**Mandatory checks when writing/editing a hardcoded `SYSTEM_PROMPT`:**

1. **Do not wrap the example template in ``` ``` ``` code fence** — LLM copies the fences into the final output. Use indented plain text or `text` block instead.
2. **Explicitly list forbidden sections** with `## 不要输出` enumeration rather than relying on absence from the example.
3. **Set hard upper bounds on chapter count** (e.g. "严格 10 个一级主题，`## 一、` 到 `## 十、`，不输出第十一章").
4. **Forbid any post-END content** ("不要输出 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 之后任何内容").
5. **Audit existing files for the drift** before patching the prompt: `grep -E '^```$|## 板块归类|## 摘要|免责声明' <file>`.

**If the prompt really needs to live in code (not the overlay tree):**

- Add a comment block at the top: `# This is a hardcoded prompt; do NOT migrate to prompts/ tree without coordinating with wiki-content-management. See references/daily-info-template-drift-2026-06-15.md for context.`
- Add a unit test that asserts the prompt's forbidden-token set is empty (see case study).
- Wire a daily/weekly `template-audit` cron that compares last N days' compiled files' structure to the target template.

See `references/daily-info-template-drift-2026-06-15.md` for the full case study.
