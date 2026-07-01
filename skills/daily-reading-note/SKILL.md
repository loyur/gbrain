---
name: daily-reading-note
version: 1.0.0
description: 每天从豆瓣随机抽一本书，用 Perplexity 搜索读书笔记和思维导图，保存到 macraw/reading/ 并编译到 macwiki/reading/
triggers:
  - daily reading note
  - 每日读书
  - 读书笔记 cron
---

# Daily Reading Note — 每日随机读书笔记

## 工作流

### Step 1: 获取随机书籍

用 `mcp_glm_web_search_prime_web_search_prime` 搜索豆瓣高分好书列表，随机选 1 本：

```
search_query: "豆瓣评分9分以上 好书推荐"
search_domain_filter: "book.douban.com"
```

从搜索结果中**随机 pick 1 本**（书名 + 作者 + 评分），如果第一批搜索结果不够理想，换关键词再搜一次（如"2025年豆瓣高分图书"、"豆瓣top250书单"）。

确认信息：书名、作者、豆瓣评分、书籍分类（如投资理财/商业管理/科技前沿/人文历史/个人成长等）。

### Step 2: 用 Perplexity 搜索读书笔记和思维导图

运行 CLI 命令搜索：

```bash
cd ~/.hermes && python3 scripts/perplexity_search.py \
  "《书名》读书笔记 思维导图 核心观点" \
  --model pro --json
```

先搜索。如果返回结果不够详细，再用类似 query 补搜一次：
```bash
python3 scripts/perplexity_search.py \
  "《书名》书评 读后感 精华总结" \
  --model pro --json
```

### Step 3: 保存 raw 到 macraw/reading/

构造 slug：`macraw/reading/reading-perplexity-{书名拼音或英文slug}-{YYYY-MM-DD}`

用 `mcp_rainevo_put_page` 保存原始稿，type=raw，包含：
- Perplexity 的完整回答
- 来源引用
- 书籍元信息（书名、作者、豆瓣评分）

### Step 4: 编译到 macwiki/reading/

确定书籍分类（从已有子目录选择）：
- `投资理财`
- `人文历史`
- `科技前沿`
- `商业管理`
- `跨分类随机`
- `个人成长`

用 `mcp_rainevo_put_page` 创建编译页，slug：`macwiki/reading/{分类}/reading-perplexity-{书名slug}-{YYYY-MM-DD}`

编译页 type=compiled，结构：
```
# 《书名》— 读书笔记与思维导图

> 来源：Perplexity Pro 搜索 | 日期：YYYY-MM-DD
> 豆瓣评分：X.X | 作者：XXX

## 书籍简介
一句话介绍。

## 核心观点
3-5 个核心观点，每个带一句话解释。

## 思维导图结构
- 中心主题：书名
  - 分支1
    - 子点
  - 分支2
    ...

## 金句摘录
3-5 条原文金句。

## 个人启发 / 可落地行动
2-3 条。

## 参考来源
- Perplexity 搜索结果原文：[[macraw/reading/原slug]]
```

### 通知规则（全局政策）

- **成功**：完全静默，不输出任何内容
- **失败**：仅输出错误摘要（自动投递飞书）
- 在 cron prompt 中已内置此规则

### 注意事项

- 如果当天已经有一本入库了（检查 macraw/reading/ 最新文件日期），不要重复创建
- 书籍分类选择最匹配的已有目录，不确定的放"跨分类随机"
- 优先选值得读的经典或高分好书，不要选冷门或低分书
- 整个流程尽量在 5 分钟内完成
