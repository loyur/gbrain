# Compile Pipeline Write-Mode Audit (2026-07-02)

> Trigger: fxbaogao 发现报告研报误写入 `finance/每日信息汇总/2026-07-02.md` 覆盖当日编译位。
> 主公要求：**编译都是追加不能是覆盖**。
> 朱雀排查 8 个文件后输出本报告。修复方案待确认后派青龙执行。

## 排查范围

| 文件 | 行数 | 角色 |
|---|---|---|
| `skills/rainevo/wiki_manager/daily_info_compile.py` | 1493 | 每日信息汇总 LLM 编译 |
| `skills/rainevo/wiki_manager/stock_merge.py` | 1876 | 个股编译 + 追加编译记录 |
| `skills/rainevo/wiki_manager/batch.py` | 1363 | batch 编译调度 |
| `skills/rainevo/wiki_manager/compiler.py` | 1940 | 编译主逻辑 |
| `skills/rainevo/wiki_manager/normalizers.py` | 1536 | 字符串处理（无文件 I/O） |
| `skills/rainevo/wiki_manager/section_merge.py` | 700 | 区域合并（无文件 I/O） |
| `skills/rainevo/wiki_manager/size_gate.py` | 181 | enforce_compiled_size 最终写入 |
| `scripts/daily_info_compile.py` | 150+ | legacy 编译路径 |
| `scripts/postcrawl_refine.py` | 1348 | raw 层写入（非 compiled） |

## 各管道写入模式汇总

### 覆盖模式（需修复）

| 函数 | 文件 | 行号 | 说明 |
|---|---|---|---|
| `main_batched()` → `atomic_write_text()` | `daily_info_compile.py` | L1001-1027 | 覆盖写入每日信息汇总页面。`preserve_append_sections()` 尝试保留旧内容，但只保留 `## 当日编译记录` h2，不保留正文 |
| `main()` → `atomic_write_text()` | `daily_info_compile.py` | L1473-1478 | 同上（另一入口） |
| `_legacy_main()` | `scripts/daily_info_compile.py` | L129-133 | legacy 路径，同样覆盖写入 |
| `enforce_compiled_size()` | `size_gate.py` | L125/133/147 | 最终写入执行者，所有 compile 都经此落盘 |

### 追加模式（正确设计）

| 函数 | 文件 | 行号 | 说明 |
|---|---|---|---|
| `_append_finance_daily_compile_record()` | `stock_merge.py` | L115 | 向每日信息汇总追加编译记录行 ✅ |
| `_append_stock_concept_targets()` | `stock_merge.py` | L243-260 | 向概念页面追加个股关联记录 ✅ |
| `upsert_section()` | `daily_info_append_raw.py` | L221-229 | marker 替换模式追加 ✅ |

### 纯字符串处理（无文件 I/O）

`normalizers.py`、`section_merge.py` 的所有公共函数都是字符串操作（拼接、替换、渲染），不直接执行文件写入。

## 根因

`daily_info_compile.py` 的 `main_batched()` 使用 `atomic_write_text()` **全量覆盖**写入 `finance/每日信息汇总/YYYY-MM-DD.md`。

`preserve_append_sections()` (L261-314) 虽尝试从旧文件抢救内容，但**仅限于**：
- `PRESERVED_APPEND_HEADINGS = ("当日编译记录",)` 中定义的 h2 section
- 提取逻辑是 `_extract_h2_section()` → 只在末尾追加该 h2
- **不保留旧版正文** → 当新 LLM 编译只含单篇研报时，旧版多源正文完全丢失

## 数据流链路

```
fxbaogao 爬虫 → news_data (category="发现报告")
  → postcrawl_refine.py 路由到 macraw/finance/raw/每日信息汇总/xxx.md  ← 已修
  → wiki_manager daily_info_compile.py 编译
  → final_body (LLM 单源输出) + preserve_append_sections() (仅保留日志 section)
  → atomic_write_text() 覆盖写入 ← 根因
```

## 最小修复方案（方案A — 扩展 preservation）

修改 `daily_info_compile.py` L261-314 的 `preserve_append_sections()`：

**当前行为**：只保留 `PRESERVED_APPEND_HEADINGS = ("当日编译记录",)` 中的 h2 heading。

**改为**：额外保留 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` marker 之后的旧版正文内容，追加到新 final_page 末尾。

```python
# 在 preserve_append_sections() 末尾新增：
auto_end_marker = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
if auto_end_marker in existing:
    after_end = existing[existing.index(auto_end_marker) + len(auto_end_marker):].strip()
    if after_end and after_end not in final_page:
        preserved.append(after_end)
```

**不修改的管道**（覆盖是正确设计）：
- `batch.py` / `size_gate.py` 的个股/概念/行业 compiled 页面 — 每篇 raw 编译为独立页面，覆盖写入正确
- `postcrawl_refine.py` — 写 raw 层，不影响 compiled 层

## 关键原则

| 页面类型 | 写入模式 | 原因 |
|---|---|---|
| 每日信息汇总（聚合页面） | **应使用追加** | 多来源内容陆续写入同一页面 |
| 个股/概念/行业（独立页面） | 覆盖写入 ✅ | 每篇 raw 编译为独立页面 |
| macraw/raw（原始数据） | 覆盖写入 ✅ | 原始层，wire-once 语义 |
