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

## 前置检查：避免重复

运行前检查今天是否已产生读书笔记（macOS `grep` 不支持 `-P`，用 `-E` 替代）：

```bash
# 检查今日是否有文件
ls -la ~/.hermes/skills/rainevo/memory/macraw/reading/*$(date +%F)*.md 2>/dev/null

# 检查已有书籍，避免重复推荐（用 grep -E 而非 grep -P）
grep -o '^title: .*' ~/.hermes/skills/rainevo/memory/macraw/reading/*.md 2>/dev/null | sort -u
```

如果今日已有文件，直接跳过不再创建。

## 工作流

### Step 1: 获取随机书籍（首选 Perplexity，备选 web_extract）

**首选：Perplexity CLI**
```bash
cd ~/.hermes && python3 scripts/perplexity_search.py \
  "豆瓣评分9分以上 经典好书推荐 豆瓣top250" \
  --model auto --json
```

**备选：web_extract 搜索 Google → 提取豆瓣页面**

当 Perplexity 不可用时，通过 `web_extract` 直接搜索 Google 并提取豆瓣书目信息：

1. 搜索豆瓣高分书单：
   ```
   https://www.google.com/search?q=site:book.douban.com+豆瓣评分9分以上+经典好书推荐
   ```
2. 从搜索结果识别书名、作者、评分
3. 提取目标书籍的豆瓣详情页获取完整信息

### Step 2: 用 Perplexity 搜索读书笔记（含 web_extract fallback）

**首选 — Perplexity CLI 搜索：**
```bash
cd ~/.hermes && python3 scripts/perplexity_search.py \
  "《书名》读书笔记 思维导图 核心观点" \
  --model pro --json
```
如果返回不够详细，补搜：
```bash
python3 ~/.hermes/scripts/perplexity_search.py \
  "《书名》书评 读后感 精华总结" \
  --model pro --json
```

**备选（Perplexity 不可用时）— web_extract 多源采集：**

使用 `web_extract` 从以下来源采集读书笔记和核心观点：

1. 搜索读书笔记文章：
   ```
   https://www.google.com/search?q=《书名》读书笔记 思维导图 核心观点 金句 毛姆
   ```
2. 提取知乎/简书等平台的详细笔记文章
3. 提取豆瓣书籍详情页（获取内容简介、原文摘录、短评、书评）
4. 采集 5-10 条原文金句和核心观点

**注意**：Perplexity 不可用时的判断标准：
- CLI 命令 exit_code=124（超时）或 exit_code=非零
- 错误信息含 "Failed to connect" 或 "Could not connect to server"

### Step 3: 保存 raw 到 macraw/reading/

> ⚠️ **路径铁律**：gbrain 的 `put_page` 以源目录（`macwiki/`）为根，slug `macraw/...` 会写入 `macwiki/macraw/...`（错误路径）。raw 内容必须直接写入文件系统。
>
> 正确做法 — 直接写文件到 `macraw/`（不走 gbrain）：
> ```bash
> MACRAW=~/.hermes/skills/rainevo/memory/macraw
> cat > "$MACRAW/reading/reading-perplexity-{slug}-{date}.md" << 'EOF'
> ---
> type: raw
> title: ...
> ---
> ...内容...
> EOF
> ```

构造文件名：`reading-perplexity-{书名拼音或英文slug}-{YYYY-MM-DD}.md`

保存到：`~/.hermes/skills/rainevo/memory/macraw/reading/`（文件系统直接写入，不走 gbrain）

### Step 4: 编译到 macwiki/reading/

确定书籍分类（从已有子目录选择）：
- `投资理财`
- `人文历史`
- `科技前沿`
- `商业管理`
- `跨分类随机`
- `个人成长`

用 `mcp_rainevo_put_page` 创建编译页，slug 不要加 `macwiki/` 前缀（gbrain 源目录已是 `macwiki/`，加前缀会写嵌套）：
- ✅ `reading/人文历史/reading-perplexity-{书名slug}-{YYYY-MM-DD}`
- ❌ ~~`macwiki/reading/人文历史/...`~~（会产生 `macwiki/macwiki/...` 嵌套）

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
- Perplexity 搜索结果原文：`~/.hermes/skills/rainevo/memory/macraw/reading/reading-perplexity-{slug}-{date}.md`（文件系统路径，不在 gbrain）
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

### Known Pitfalls

| 陷阱 | 原因 | 解决方法 |
|------|------|----------|
| `grep -P` 报错 | macOS grep 不支持 PCRE（`-P` 选项） | 改用 `grep -E` + 转义，或 `grep -o '^title: .*'` |
| Perplexity 连接超时 | Cookie 过期 / 网络问题 | 运行 `python3 ~/.hermes/scripts/perplexity_refresh_cookies.py`；若仍失败，切到 web_extract fallback |
| web_extract 豆瓣页面返回"页面不存在" | 豆瓣有多个 edition，subject ID 不同 | 从 Google 搜索结果复制正确的豆瓣 subject URL（检查是否含数字 ID） |
| 今日已产生笔记却重复运行 | 无重复检测 | 用前置检查的 `grep -E` 命令查今天已有文件 |
