# Wikilink 完整性分解分析方法

> 2026-07-05 实战提炼 | 场景：主公报 747 条"断裂 wikilink"，实际分解后仅 ~15 条真正断裂

## 问题

原始报告说 macwiki 中有 747 条 "broken wikilinks" 或 "悬空链接"。如果直接用 grep 匹配 `[[...]]` 并检查文件不存在，结果会严重高估——大部分"断裂"实际上是**假阳性**。

## 三层分解法

不要一次性统计「所有不存在的目标」。按**来源类型**分层分析：

### 第 1 层：Index.md 自动生成的简短引用

**特征**：
- 来源：`index.md` 或 `README.md` 等自动生成的索引文件
- 格式：`[[000001.SZ-平安银行]]`，**无路径前缀**
- 文件实际存在但路径解析不同：文件在子目录 `finance/个股分析/` 下，而 wikilink 写的是简写同目录引用

**检测方法**：
```python
# 检查简写引用是否在实际子目录中存在
import os
broken = []  # 来自 grep 的全部断裂列表
actual_missing = []
for ref in broken:
    found = False
    # 尝试已知的子目录前缀
    for prefix in ['', 'finance/个股分析/', 'finance/港股/', 'finance/北交所/', 'finance/美股和其他/']:
        if os.path.isfile(f'./{prefix}{ref}.md'):
            found = True
            break
    if not found:
        actual_missing.append(ref)
```

**判断**：
- ✅ 在子目录中存在 → **假阳性**（index 简写形式，wikilink 解析器可正常解析）
- ❌ 在任何可能目录都不存在 → 进入第 2 层

### 第 2 层：YAML Frontmatter 中的概念标签/非链接数据

**特征**：
- 来源：cross_references YAML 字段（`same_theme`、`related_topics` 等）
- 文件在 `finance/个股分析/` 下有对应 `.md`，但 cross_references 中引用了 `5G`、`新能源汽车`、`半导体` 等概念标签
- 这些标签来自东方财富等数据源，被生成器**误放入「引用」数组**，实际是标签（tag）语义而非文件引用

**检测方法**：
```python
# 检查 cross_references 中的值是否在子目录中
# 如果在子目录中不存在且匹配 概念/板块 特征 → 标签数据
import re
concept_patterns = [
    r'^[A-Z0-9]*(概念|产业|制造)$',   # 5G概念、AI产业
    r'^[A-Za-z0-9\u4e00-\u9fff]+$',   # 纯中文或英文概念标签
]
for ref in remaining_broken:
    is_concept = any(re.match(p, ref) for p in concept_patterns)
```

**判断**：
- ✅ 匹配概念标签模式 → **假阳性**（标签数据，不是 wikilink 目标）
- ✅ 是短中文词（≤4 字）→ **高概率假阳性**（概念/板块名称）
- ❌ 是时间戳格式 slug（`YYYYMMDD_HHMMSS-source-title-N`）→ 真缺新闻 page，进入第 3 层

### 第 3 层：真正缺失的文件引用

**特征**：
- 时间戳 slug（`20260630_160101-知识星球-...`）→ 新闻/研报在 macraw 中存在但未编译为 macwiki
- 极少数 A 股/港股代码 → 代码本身存在但对应文件未生成

**检测**：
```bash
# 检查是否在 macraw 中存在（raw 有但未编译）
MACRAW=~/.hermes/skills/rainevo/memory/macraw
while IFS= read -r ref; do
    raw=$(find "$MACRAW" -name "${ref}.md" 2>/dev/null | head -1)
    if [ -n "$raw" ]; then
        echo "$ref: RAW EXISTS (needs compile)" 
    else
        echo "$ref: TRULY MISSING"
    fi
done < /tmp/truly_broken.txt
```

## 分层统计模板

按以上 3 层分解后，报告格式：

```
### Broken Wikilink 分解报告

| 层 | 类别 | 数量 | 性质 |
|----|------|------|------|
| L1 | index.md 简写引用 | N | 假阳性，文件实际存在 |
| L2 | cross_references 概念标签 | N | 假阳性，标签数据非链接 |
| L3a | 时间戳 slug (raw 存在) | N | 真缺 page，需编译 |
| L3b | 股票代码 (无文件) | N | 真缺，需生成 |
| | **总计真正断裂** | **~N** | |
```

## 实战案例（2026-07-05）

| 层 | 初始统计 | 分解后 | 结论 |
|----|---------|--------|------|
| L1 | 2843 | 100% 在 `finance/个股分析/` 存在 | 假阳性，index.md 简写 |
| L2 | 91 | 概念标签（5G、新能源汽车等） | 假阳性，数据源混入标签 |
| L3 | 13+2=15 | 13 个时间戳 slug + 2 个港股代码 | 真正需处理 |

**原始 4034→747 断裂数字 → 实际真正断裂 ~15 个**。99.6% 是假阳性。

## 防坑原则

1. **不要一次性跑 grep 统计**—先分层再分类
2. **index.md 中的 `[[...]]` 可能是相对路径等效**（文件在同一 index.md 作用域内）
3. **cross_references 中的值不一定是 wikilink 目标**—数据生成器常把标签混入引用数组
4. **不存在的目标 ≠ 需要修复**—概念标签不需要对应页面
5. **时间戳 slug 缺失通常是「已爬未编」或「已删除」**—检查 macraw 是否存着原始文件
6. **个股代码引用要到 `finance/个股分析/` + 子目录下去找**，不在根目录
