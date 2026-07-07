# Compile Marker Dedup — 跨文件统一去重

## 问题

`batch.py` 和 `stock_merge.py` 各自在 `_append_finance_daily_compile_record()` 中生成 HTML comment marker 写入 `每日信息汇总/{day}.md`。

两个文件的 marker 格式**不相同**：

| 文件 | raw 参数类型 | 旧 marker 格式 |
|------|-------------|----------------|
| `batch.py` | `raw_path: Path`（单文件） | `<!-- finance-compiled-daily: {target} <- {raw_rel} -->` |
| `stock_merge.py` | `raw_sources: list[str]`（多文件） | `<!-- finance-compiled-daily: {target} <- {raw_1};{raw_2}... -->` |

当同一 raw 文件先被 batch.py 单独编译（标记 A），后被 stock_merge.py 合并编译（标记 A;B;C），两个 marker 字面量不同，`if marker in text` 去重失效，导致每日信息汇总文件**重复追加记录**。

## 修复方案

### 1. 抽取共享函数到 `_shared.py`

```python
def _make_compile_marker(target_rel: str, raw_sources: list[str]) -> str:
    """Build a unified compile-record marker for daily info dedup."""
    raw_part = ";".join(sorted(raw_sources))
    return f"<!-- finance-compiled-daily: {target_rel} <- {raw_part} -->"
```

关键设计：
- **sorted()** — raw 源排序后 join，保证同一集合始终产生相同 marker（不论传入顺序）
- **输入统一为 list[str]** — batch.py 传 `[raw_rel]`，stock_merge.py 传 `raw_sources`
- **单元素 join** — `";".join(["path"]) == "path"`，与旧 batch.py 输出兼容

### 2. 调用点

```python
# batch.py（单 raw 源）
marker = _make_compile_marker(target_rel, [raw_rel])

# stock_merge.py（多 raw 源）
marker = _make_compile_marker(target_rel, raw_sources)
```

### 3. 函数签名不变

两个文件的 `_append_finance_daily_compile_record()` 签名完全未改：
- `batch.py`: `*, config, target_path, raw_path, category, subcategory, title`
- `stock_merge.py`: `*, config, target_path, raw_sources, category, title`

## 验证

```python
# 单源 → 输出兼容
_make_compile_marker("个股分析/A", ["raw/A.md"])
# "<!-- finance-compiled-daily: 个股分析/A <- raw/A.md -->"

# 多源 → 排序确定
_make_compile_marker("个股分析/A", ["raw/B.md", "raw/A.md"])
# "<!-- finance-compiled-daily: 个股分析/A <- raw/A.md;raw/B.md -->"
# 与 ["raw/A.md", "raw/B.md"] 传入结果一致
```

## 适用场景

- **1 raw → 1 compiled**（batch.py 的 `_process_raw_file`）→ 写日常信息汇总记录
- **N raw → 1 compiled**（stock_merge.py 的 `_merge_stock_compile`）→ 写同一 compiled 的合并记录
- 交叉场景：同一 raw 先被 batch 编译、后随其他 raw 被 stock_merge 编译 → marker 格式一致，去重正常工作

## 原则

- 两个文件中有**结构一致但实现不同**的逻辑（marker 生成 + dedup），应提取到 `_shared.py`
- `sorted()` 保证相同数据集产生相同字符串——对 dedup 场景是必需的
- 不改函数签名以确保所有调用点（compile 流水线、test、recompile 脚本）零改动
