# daily_info 编译模板漂移案例（2026-06-15）

## 案例概述

每日信息汇总（`finance/compiled/每日信息汇总/YYYY-MM-DD.md`）从 2026-06-10 起持续漂移，06-15 产物严重偏离 06-07 干净模板。本案例用于反查 prompt 模板设计与回归测试。

## 现象（2026-06-15 vs 2026-06-07）

| 元素 | 06-07（干净模板） | 06-15（当前） |
|---|---|---|
| 总行数 | 295 | 415 |
| 章节数 | 10（一到十） | 16（一到十六） |
| ``` ``` ``` code fence 包裹 | 无 | 有（line 95→403） |
| `## 板块归类` | 无 | 有 |
| `> 免责声明` | 无 | 有 |
| `## 摘要` / `## 关键信息` / `## 来源锚点` | 无 | 有 |
| `## 小作文/段子群总结`（END 外） | 无 | 有（含 26690 字符 pytest 污染） |
| `## 当日编译记录`（END 外） | 无 | 有 |
| tags 格式 | inline `[xxx, yyy]` | 加粗 `- **xxx**` 列表 |
| `owner: xuanwu` frontmatter | 无 | 有 |

## 漂移时间线

| 日期 | code fence | 板块归类 | 小作文/段子群 | 当日编译记录 |
|---|---|---|---|---|
| 06-07 | 无 | 无 | 无 | 无 |
| 06-09 | 无 | 有 | 有 | 无 |
| 06-10 | **有** | 有 | 有 | 无 |
| 06-11 | 无 | 无 | 有 | 无 |
| 06-12 | 有 | 有 | 有 | 无 |
| 06-13 | 有 | 有 | 有 | 有 |
| 06-14 | 有 | 有 | 无 | 有 |
| 06-15 | 有 | 有 | 有 | 有 |

## 根因（两处代码）

### A. 硬编码 `SYSTEM_PROMPT` 漂移

文件：`/Users/loyuruan/.hermes/skills/rainevo/wiki_manager/daily_info_compile.py:989-1053`

当前 `SYSTEM_PROMPT` 是 Python 字符串硬编码，**不**走 `prompts/finance/每日信息汇总.md` overlay 树。问题：

- 示例模板被三反引号 ` ``` ` code fence 包裹 → LLM 把 ``` 当字面量输出
- 示例模板要求 LLM 输出 `## 板块归类` / `## 摘要` / `## 关键信息` / `## 来源锚点` / `免责声明` → 06-07 没有这些 section
- "## 十一、行业概念标签汇总（编号按前文递增，不要输出 N 字面量）" 引导 LLM 增扩章节

### B. `PRESERVED_APPEND_HEADINGS` 跨编译污染

文件：`/Users/loyuruan/.hermes/skills/rainevo/wiki_manager/daily_info_compile.py:174`

```python
PRESERVED_APPEND_HEADINGS = ("小作文/段子群总结", "当日编译记录")
```

`preserve_append_sections()` 每次编译都从上次文件保留这两个 H2 section 追加到新文件末尾。即使 LLM 不再生成，旧的污染也会跨编译传播。`_clean_compile_record_section` 试图过滤 `_PYTEST_TMP_MARKERS`，但仅部分有效。

## 修复方案（朱雀出方案，**青龙执行落地，commit `217577c`**）

**执行结果（2026-06-15 20:30 落地）**：

- commit `217577c fix(wiki): restore daily info template guardrails`
- `daily_info_compile.py` +215/-41 行
- 新增 `tests/test_daily_info_template.py` 118 行（3 个测试覆盖）
- 06-15 文件重编译：223 行 / 27KB，符合 06-07 模板
- 51/51 测试全 PASS（含原有 43 个）

详见 `/tmp/zhuque_daily_info_template_revert_plan.md`（777 行）。核心：

1. 替换 `SYSTEM_PROMPT` 为 06-07 风格（不包裹 code fence、明确 forbidden sections、明确 10 章节上限、明确不输出 END 之后内容）
2. `PRESERVED_APPEND_HEADINGS` 改为 `()`（选项 A：完全禁用）
3. `page_frontmatter()` 移除 `owner: xuanwu` / `provenance.executor: xuanwu`，tags 改 inline array + 清洗
4. 新增 `test_daily_info_template.py` 三个测试：
   - `SYSTEM_PROMPT` 不含 forbidden tokens
   - `preserve_append_sections` 不追加旧污染
   - `page_frontmatter` 输出 06-07 风格
5. dry-run 06-15 到隔离 state root + 结构 gate（无 ```、无 forbidden sections、10 H2、END 后无内容、frontmatter 无 `owner: xuanwu`）
6. 正式单日重编译 06-15（备份到 `state/wiki-archive/daily_info_revert_backup/`）

## 结构 gate 脚本（一次性，`/tmp/check_daily_info_0607_structure.py`）

```python
from pathlib import Path
import re, sys
p = Path(sys.argv[1])
s = p.read_text(encoding='utf-8')
forbidden = ['```', '## 板块归类', '## 摘要', '## 关键信息', '## 来源锚点', '免责声明', '## 小作文/段子群总结', '## 当日编译记录']
for x in forbidden:
    assert x not in s, f'forbidden token found: {x}'
assert '<!-- AUTO-GENERATED:WIKI-MANAGER START -->' in s
assert '<!-- AUTO-GENERATED:WIKI-MANAGER END -->' in s
end = '<!-- AUTO-GENERATED:WIKI-MANAGER END -->'
assert not s.split(end, 1)[1].strip(), 'content exists after END marker'
h2 = re.findall(r'^##\s+[一二三四五六七八九十]、', s, flags=re.M)
assert len(h2) == 10, f'H2 chapter count != 10: {len(h2)}'
assert 'owner: xuanwu' not in s
assert '**' not in s.split('---', 2)[1], 'frontmatter contains markdown bold markers'
print('OK', p)
```

## 教训 / 回归预防

- **硬编码 prompt 是反模式** — 任何 `SYSTEM_PROMPT = """..."""` 写进 `*.py` 的位置，都是 prompt 治理盲区。Wiki 范畴优先用 `prompts/{domain}.md` + `prompts/{domain}/{category}.md` overlay 树。
- **示例模板不要包 ``` code fence** — LLM 会复制到输出。要么用纯缩进块，要么用 `text` 代码块，要么完全不用代码块。
- **不要用 "等等" 引导 LLM 自由发挥** — 必须显式列 "严格 10 章节"、"不输出第 11 章" 之类的硬约束。
- **`preserve_append_sections` 是污染传播器** — 默认应禁用；如需保留人工 section，应走数据源驱动而非"读旧文件复制"。
- **frontmatter 字段来源必须单一** — `owner` / `executor` / `provenance` 等元数据字段不应在 LLM prompt 里提及，让脚本单一来源生成；不要让 LLM 在 final body 里复述元数据。
- **历史文件不批量回退** — 改完 prompt 后只修未来生成；历史走"另开受控迁移任务"，不挂靠常规派工。

## 相关 commit 模式（已落地 2026-06-15 20:30）

- ✅ commit `217577c fix(wiki): restore daily info template guardrails`（青龙执行）
- `CODEX_REVIEW_PATHS` 限定本次改动文件：
  - `skills/rainevo/wiki_manager/daily_info_compile.py`
  - `skills/rainevo/wiki_manager/tests/test_daily_info_template.py`

## 延伸：DeepSeek 兜底审查（commit `a4f6219` 2026-06-15 21:16 落地）

主公 2026-06-15 进一步指示"每次编译都让 deepseek 模型兜底审查一次"。朱雀出方案（推荐选项 D：审查失败阻塞 deliver、本地文件保留），主公选 D，青龙执行 commit `a4f6219 feat(wiki): add deepseek fallback audit for daily_info compile`：

- `daily_info_compile.py` +188 行（DeepSeek audit 函数 + 3 个 prompt helper）
- `daily_info_daily_cron.py` +67 行（集成 + summary 字段 + 阻塞逻辑）
- `test_daily_info_template.py` +208 行（4 个新测试 + 2 个 sample 页面）
- dry-run 三窗口全 PASS + 回溯审查 06-10~14 已生成 `/tmp/deepseek_audit_history_2026-06-10_to_2026-06-14.md`
- 51/51 测试全 PASS

模式总结（class-level）：**LLM 编译 + 第二 LLM 审计 = 双 LLM 架构**，对单 LLM 自由发挥风险的工程化防御。详见 `wiki-content-management` SKILL.md 的 "LLM Audit 兜底审查模式" 节。
