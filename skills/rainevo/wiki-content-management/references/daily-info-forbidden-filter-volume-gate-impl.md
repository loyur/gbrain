# Forbidden-Section Filter + Volume Gate Implementation

**commit `9e28f423`，2026-07-07**。体现 Wiki 铁律 2（先读再编译）+ 铁律 3（不覆盖，必须编译融合）。

> ⚠️ 本文描述的是 `daily_info_compile.py` 里**真实落地**的实现。
> 早期版本曾设计过 `_clean_forbidden_sections()`（4-Phase 智能 cleaning）+
> `_check_page_volume()`（写时拆 `_A/_B.md` 分片）+ `--forbidden-filter` 开关，
> 但那套被废弃；最终落地的是下面这套**极简、确定性**的实现。
> （被废弃版本的函数名在本文末「历史注记」列出，方便对照旧文档。）

## Files Changed

- `skills/rainevo/wiki_manager/daily_info_compile.py`
- `skills/rainevo/wiki_manager/tests/test_daily_info_template.py`（新增 5 个回归测试）

## 核心机制：两层防护，都在 `preserve_append_sections()` 内

### 层 1 — `_filter_forbidden_sections()`：整段丢弃 forbidden H2

**位置**：`daily_info_compile.py` 模块级函数，由 `preserve_append_sections()` 在
preserve 各段（PRESERVED_APPEND_HEADINGS + AUTO-END 之后的 legacy body）上调用。

**行为**：扫描文本，遇到 `_FORBIDDEN_SECTION_PREFIXES` 里的 `## ` H2 标题时，
**把标题 + 该 H2 下直到下一个 `## ` 的正文一起删掉**（不是只删标题行）。
结果为空则返回 `None`。

**forbidden 清单**（`_FORBIDDEN_SECTION_PREFIXES`）：

| 类型 | 条目 |
|------|------|
| 模板残留（重点） | `## Manual Notes`、`## 当日编译记录` |
| 旧模板字段 | `## 板块归类`、`## 摘要`、`## 关键信息`、`## 来源锚点`、`## 小作文/段子群总结` |
| 法律/风险 | `## 免责声明`、`## 风险提示`、`## 法律声明` |

> **为什么 Manual Notes / 当日编译记录 也被禁**：这俩是模板残留，每次重编译
> 都会被旧 preserve 逻辑截断后重新追加，越积越多（07-03 一页曾堆 14 份重复 +
> 153KB 垃圾）。compile record 可从 `state/daily_info` raw 重建，页面里不需要。

**关键设计点**：
- **没有 CLI 开关**。filter 无条件内嵌在 `preserve_append_sections()` 里。
  不存在 `--forbidden-filter` / `--forbidden-filter-dry-run` 这类 flag。
- **不是 regex 暴力删**，但也不是旧的"4-Phase 智能 cleaning"——是简单的
  H2 段落整体丢弃（heading + body）。确定性、可测试。

### 层 2 — `--max-page-bytes`：整页体积硬上限

**位置**：`preserve_append_sections(page_path, final_page, max_page_bytes=)` 参数。

**行为**：preserve 段全部追加后，若 `len(final_page) > max_page_bytes`，
**从最旧的 preserve 段开始逐个丢弃**，直到降回阈值内；仍超则保留干净正文。
这是防止「每段截断 + 重复追加」滚雪球的硬上限。

**CLI**：

| Flag | Type | Default | Description |
|------|------|---------|-------------|
| `--max-page-bytes` | int | `61440` (60KB) | preserve 后整页硬上限，超阈值丢最旧 preserve 段 |
| `--max-page-size` | int | `51200` (50KB) | **既有**，触发 `split_large_page` 按 H2 拆 `_pt2.md` 分片（与上面并存，职责不同：一个丢内容、一个拆文件） |

### 与既有 `split_large_page()` 的关系

- `split_large_page()`（既有函数，未改）：写入时若单文件 > `--max-page-size`(50KB)，
  按 `## ` H2 边界拆成 `{date}.md` + `{date}_pt2.md` ... 多文件。
- 本次新增的 `--max-page-bytes`(60KB) 跑在 preserve 阶段（更早），丢弃垃圾段；
  `split_large_page` 跑在写入阶段（更晚），拆分干净的大正文。
- 两者**不冲突**：先丢垃圾（preserve），再拆大文件（write）。

## Integration Points

```python
# main_batched() / main() 两个写页点的调用链：
final_page = preserve_append_sections(
    page_path, final_page, max_page_bytes=args.max_page_bytes)
    # 内部：_filter_forbidden_sections() 丢 forbidden 段
    #       超 max_page_bytes 时丢最旧 preserve 段
# 写入阶段（既有逻辑，未改）：
written_paths = split_large_page(page_path, final_page, max_size=args.max_page_size)
    # 超 max_page_size(50KB) 时按 H2 拆 _pt2.md
```

## 根因（为什么需要这两层）

`preserve_append_sections()` 旧版本有两个缺陷导致垃圾堆积：

1. **体积门禁失效**：`_MAX_PRESERVE_CHARS(8192)` 是**每段**截断，不是整页上限。
   多个 AUTO-END 标记 + 重复段时，每次重编译都截断后重新追加，越滚越大。
2. **filter 是半成品**：旧 `_filter_forbidden_lines()` 只删**标题行**却保留
   标题下正文（orphan content）；且 Manual Notes / 当日编译记录 没进 forbidden
   列表，模板残留成片堆积。

## Verification

```python
from skills.rainevo.wiki_manager.daily_info_compile import (
    _filter_forbidden_sections, preserve_append_sections,
)

# 层 1: 整段丢弃 forbidden H2（heading + body 都没了）
text = "## 板块归类\n\n- 当前板块：AI\n\n## 一、宏观\n\n正文。\n"
result = _filter_forbidden_sections(text)
assert "## 板块归类" not in result
assert "当前板块" not in result      # body 也被删
assert "## 一、宏观" in result
assert "正文。" in result

# 层 2: 超阈值时丢最旧 preserve 段，干净正文始终保留
out = preserve_append_sections(page_path, final, max_page_bytes=500)
assert len(out.encode("utf-8")) <= 500
```

完整测试见 `wiki_manager/tests/test_daily_info_template.py`：
`test_filter_forbidden_sections_*`（4 个）、
`test_preserve_append_sections_respects_max_page_bytes`、
`test_preserve_append_sections_drops_manual_notes_compile_record`。

## 历史注记：被废弃的并发实现

早期（commit `6d848138`，朱雀并发提交）曾落地过一套更复杂的实现，后被
`9e28f423` 回退，函数名记录在此供对照旧文档：

| 废弃名（不存在） | 实际替代 |
|---|---|
| `_clean_forbidden_sections()` | `_filter_forbidden_sections()` |
| `_check_page_volume()` | `split_large_page()`（既有，未改名） |
| `--forbidden-filter` / `--no-forbidden-filter` | 无（filter 无条件开启） |
| `--forbidden-filter-dry-run` | 无 |
| `--max-page-bytes-only` | 无 |

`grep _clean_forbidden_sections\|_check_page_volume daily_info_compile.py`
应返回 0。若旧文档/旧会话提到这些名字，以本文为准。

## 与已落地审计的关系

`_run_structure_audit()` 跑在 **post-write** 阶段且 informational-only
（`daily_info_daily_cron.py` 调用，结果 `not blocking`），无法阻止污染落地。
本工具在 **write-before**（preserve 阶段）提供确定性 Python 级的污染阻断。
