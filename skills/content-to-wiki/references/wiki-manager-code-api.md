# wiki_manager 代码 API 速查

> 编译管线核心函数位置、签名、关键逻辑。用于 content-to-wiki Step 4b/4c 扩展或编译管线调试。
> 更新日期：2026-07-06

## 核心文件

| 文件 | 行数 | 职责 |
|------|------|------|
| `wiki_manager/normalizers.py` | ~1714 | 路径计算、slug 规范化、分类校验 |
| `wiki_manager/llm_stages.py` | ~700+ | LLM 增量合并、manifest 管理 |
| `wiki_manager/stock_merge.py` | ~400+ | 个股检测、代码校验、名称别名 |
| `wiki_manager/compiler.py` | ~1600+ | 编译主循环、raw 文件处理 |
| `config/wiki_classification.yaml` | ~2097 | 分类白名单、source_category_map |

## 概念编译相关函数

### `_finance_concept_wiki_stem(category, subcategory)` — normalizers.py ~L1416-1422

计算概念 wiki 的 slug stem。使用 `FINANCE_CONCEPT_ALIASES` 映射：

```python
FINANCE_CONCEPT_ALIASES = {
    ("AI算力", "高速铜连接"): "铜缆高速连接",
    ("AI算力", "铜连接"): "铜缆高速连接",
    # ... 更多别名映射
}
def _finance_concept_wiki_stem(category, subcategory):
    # 先查别名表，无匹配则返回 subcategory 末段
```

**关键**：category（如 `AI算力`）和 subcategory（如 `高速铜连接`）的组合会映射到 canonical stem。

### `_subcategory_keyword_map` — normalizers.py ~L1425-1456+

概念关键词到 subcategory 的映射，用于从原文关键词反推概念分类。

### `_compiled_target_path(target_root, filename, frontmatter)` — normalizers.py ~L1668-1714

计算 compiled 文件的完整路径。逻辑链：
1. 从 frontmatter 提取 domain/category
2. category 必须通过 `_assert_category_allowed` 白名单校验
3. 按 domain/category 构建 `{target_root}/{domain}/{category}/{stem}.md`

**关键**：`_assert_category_allowed` 会拒绝非白名单 category，导致写入失败。

### `_finance_concept_candidate(raw_content, title, frontmatter)` — normalizers.py

从 raw 内容检测关联概念候选。三条路径：
1. 代码反向映射（个股代码 → 概念板块）
2. 概念名匹配（关键词表）
3. 关键词兜底（`_subcategory_keyword_map`）

## 个股编译相关函数

### `_validate_stock_code(code_str)` — stock_merge.py ~L334

股票代码校验和格式化。规则：

| 交易所 | 前缀 | 代码范围 |
|--------|------|----------|
| SZ | `.SZ` | 000/001/002/003/200/300/301 |
| SH | `.SH` | 600/601/603/605/688/689 |
| BJ | `.BJ` | 400/83x-87x/920 |
| HK | `.HK` | 5 位数字 |
| TW | `.TW` | 4 位数字 |
| US | `.US` | `[A-Z]{1,6}` |

**特殊**：`920xxx` 自动修正为 `.BJ`。纯 6 位数字无前缀时需推断交易所。

### `_stock_concept_note(stock_name, stock_code)` — stock_merge.py ~L198

为个股生成概念关联注释文本。

### `_append_stock_concept_targets(stock_data, title, raw_content)` — stock_merge.py ~L213+

检测 raw 内容中涉及的个股，追加到个股 wiki 索引。

### `StockNameAlias` — stock_merge.py ~L160

个股名称别名系统。将简称/昵称映射到官方全称（如 `中芯` → `中芯国际`）。

### `STOCK_FILENAME_RE` — stock_merge.py ~L318

个股文件名正则：匹配 `{code}.{exchange}-{name}.md` 格式。

### `RAW_STOCK_INDEX_NAME` — stock_merge.py

个股 raw 索引文件名常量：`wiki_raw_stock_index_finance.json`。

## LLM 编译接口

### `llm_incremental_merge(existing_body, new_raw_content, old_manifest_summary, target_title, target_category, required_sections)` — llm_stages.py ~L536

LLM 增量合并。返回：
```python
{
    "merged_body": str,      # 合并后正文
    "merge_type": str,       # "full" | "incremental"
    "changes_summary": str,  # 变更摘要
    "model": str,            # 使用的模型
    "provider": str,         # 提供者
    "tokens": dict           # token 用量
}
```

### `llm_compile_page(...)` — llm_stages.py ~L525

**尚未实现**（`NotImplementedError` placeholder）。当前编译走 `llm_incremental_merge`。

## 编译管线入口

### `_process_raw_file(filepath, config)` — compiler.py ~L1503+

单文件编译主函数。调用链：`_process_raw_file` → `_call_with_configured_llm` → `llm_incremental_merge` → 写入 compiled。

### batch.py 全量扫描

cron 触发的全量编译：扫描 macraw 所有 raw 文件 → 逐文件调用 `_process_raw_file` → 检测概念/个股关联 → 更新对应 compiled 页面。

**与 content-to-wiki 的关系**：content-to-wiki Step 4b/4c 是实时加速通道（单篇入库即编译），batch.py cron 是兜底全量扫描。两者最终都调用同一套编译函数。
