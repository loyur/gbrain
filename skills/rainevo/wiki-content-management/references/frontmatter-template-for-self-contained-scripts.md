# Frontmatter Template for Self-Contained Scripts

> 适用：绕过 `wiki_manager compile` 管线、直接写 macwiki 文件的独立爬虫/编译脚本。
> 2026-06-30 实战案例：`scripts/crawlers/retail_sentiment_a_share.py`

## 问题

自包含脚本通过 `put_page` 或直接写 markdown 文件写入 wiki，不受 `wiki_manager compile` 的 frontmatter 合规约束。
每次运行都会产生 `type: note`（无效类型）、缺 `title`/`tags`/`category`/`provenance` 的页面。

## 解法

在脚本中定义 `FRONTMATTER_TEMPLATE` 常量，在新文件创建时自动嵌入合规 frontmatter。

### 模板（通用版）

```python
FRONTMATTER_TEMPLATE = """---
title: "{date} {主题}"
type: analysis  # 或 concept / source-summary / compiled（不得用 note）
tags: [{category}, {tag1}, "{date_tag}"]
category: {category}
domain: finance  # 或 ai / reading
created: {iso_date}
provenance:
  workflow: self-contained-crawl
  source:
    - {来源1}
    - {来源2}
---

"""

def write_page(page_path: Path, target_date: date, body: str) -> str:
    """写 wiki 页面，自动补 frontmatter（仅新文件）。"""
    fm = FRONTMATTER_TEMPLATE.format(
        date=target_date.isoformat(),
        date_tag=target_date.isoformat().replace("-", ""),
        iso_date=target_date.isoformat(),
        category="散户情绪",  # 按实际分类换
        tag1="retail-sentiment",  # 按实际换
        主题="散户情绪",
        来源1="小红书主站正文/评论",
        来源2="雪球热门动态/热股讨论",
    )
    if page_path.exists():
        current = page_path.read_text(encoding="utf-8")
        if current.startswith("---"):
            return current  # 已有 frontmatter，保留
        return fm + current
    return fm + body + "\n"
```

### 法规字段清单

| 字段 | 必须 | 合法值 |
|------|------|--------|
| `title` | ✅ | 字符串 |
| `type` | ✅ | `concept`, `entity`, `analysis`, `procedure`, `source-summary`, `risk-alert`, `question`, `meta`, `log`, `index`, `compiled`（`note` 已弃用） |
| `tags` | ✅ | 字符串列表 |
| `category` | ✅ | 对应 macwiki/index.md 中该 domain 的合法板块 |
| `domain` | ✅ | `finance`, `ai`, `reading` |
| `created` / `date` | ✅（至少一个） | ISO日期 |
| `provenance` | ✅（compiled 页） | dict，含 `workflow` 和 `source` |

### 验证

```bash
# 检查生成的页面 frontmatter
head -20 <page>.md | grep -E '^(type|title|tags|category|domain|provenance):'
# type 不能是 note
grep -c '^type: note' <page>.md && echo "❌ INVALID TYPE" || echo "✅ type OK"
```
