# Wiki Compiled 文件批量清理（2026-06-22）

## 背景

`finance/compiled/个股分析/` 下 3300 个 compiled 文件累积了大量冗余内容：
- `## 冲突与待核实` / `### 冲突与待核实`（2900+ 文件）
- `## Manual Notes`（2900+ 文件）
- `cross_references` 中灌入大量无关个股（2900+ 文件）

主公指示批量清理，保留与个股直接相关的研报/新闻/分析内容。

## 清理脚本

**路径**: `~/.hermes/scripts/wiki_cleanup_batch.py`

### 用法

```bash
# 全量处理（串行）
python3 ~/.hermes/scripts/wiki_cleanup_batch.py

# 处理第 N 批（从0开始，每批20个）
python3 ~/.hermes/scripts/wiki_cleanup_batch.py 0 20

# Dry-run（不写文件，只统计）
python3 ~/.hermes/scripts/wiki_cleanup_batch.py --dry-run
```

### 清理规则

1. 删除 `冲突与待核实` section（任意 heading 级别 `##`/`###`）
2. 删除 `Manual Notes` section（任意 heading 级别）
3. 清空 frontmatter `cross_references` 为空结构 `{"related_topics": [], "same_sector": [], "same_theme": []}`
4. 保留所有个股直接相关的研报/新闻/分析内容

### 2026-06-22 执行结果

| 指标 | 数值 |
|------|------|
| 已清理文件 | 2970 |
| 空/无 frontmatter | 330（不动） |
| 原始总大小 | 37,526,247 bytes |
| 清理后总大小 | 32,958,838 bytes |
| 节省 | 4,567,409 bytes (12.2%) |

## ⚠️ Pitfalls

### 1. 正则 `\{[^}]*\}` 不匹配嵌套 JSON

`cross_references` 的值是嵌套 JSON（`same_sector` 数组内含字符串）。

```python
# ❌ 失败：只匹配到第一个 }
re.sub(r'cross_references:\s*\{[^}]*\}', replacement, fm)

# ✅ 正确：手动 brace counting
cr_match = re.search(r'cross_references:\s*\{', fm)
if cr_match:
    depth = 1
    i = cr_match.end()  # position of opening {
    while i < len(fm) and depth > 0:
        if fm[i] == '{': depth += 1
        elif fm[i] == '}': depth -= 1
        i += 1
    new_fm = fm[:cr_match.start()] + replacement + fm[i:]
```

### 2. Heading 级别不固定

`冲突与待核实` 和 `Manual Notes` 的 heading 级别不统一：
- 大部分文件用 `### 冲突与待核实`（非 `##`）
- 部分文件用 `## 冲突与待核实`

**必须用通配匹配**：`re.match(r'^#+\s+' + re.escape(sec_name) + r'\s*$', stripped)`

### 3. `re.sub()` 返回 None（TypeError）

当 `re.sub()` 的模式在字符串中无匹配时，返回 `None`（非空字符串）。直接赋值会抛 `TypeError: expected string or bytes-like object, got 'NoneType'`。

```python
# ❌ 崩溃
result = re.sub(pattern, replacement, text)
return result  # None if no match

# ✅ 安全
result = re.sub(pattern, replacement, text) or text
```

### 4. macraw/macwiki 数据在 .gitignore 内

`skills/rainevo/memory/macwiki/` 下的 `finance/`、`ai/`、`reading/` 目录全部被 `.gitignore` 排除。修改这些文件后**不走 git commit**，由坚果云同步。

### 5. 空文件和无效文件

3300 个文件中：
- 1 个空文件（`600587.SH-新华医疗.md`，0 bytes）
- 329 个无 frontmatter 文件（不以 `---` 开头）
- 这些文件应跳过，不做清理

## 脚本位置说明

- `~/.hermes/scripts/wiki_cleanup_batch.py` — 最终版批量清理脚本
- `~/.hermes/scripts/wiki_cleanup_single_batch.py` — 早期单批版本（已被 batch 版取代，可删除）

## 后续使用

如需对其他 compiled 目录（如 `每日信息汇总/`、`板块/` 等）执行类似清理：
1. 修改脚本 `DIR` 变量指向目标目录
2. 可能需要调整 `REMOVE_SECTIONS` 列表
3. 先 `--dry-run` 验证效果再正式执行
