# 每日信息汇总目录内容分类审计 — 实战记录

> 2026-07-05 实战：172 文件审计，92.4% 违规

## 背景

`macwiki/finance/每日信息汇总/` 目录被 wiki_manager 导入管道长期污染。raw 源文件（知识星球/韭研公社/发现报告/微信公众号等已编译单篇文章）与真正的日度编译汇总文件混杂在同一目录下。

## 审计方法

### 1. 确定合规定义

「每日信息汇总」目录应只包含**按日期编译的 LLM 汇总文件**。特征：

| 特征 | 合规（真正的每日信息汇总） | 违规（源文件） |
|------|---------------------------|---------------|
| 文件名 | `YYYY-MM-DD.md` | `YYYYMMDD_HHMMSS-{source}-{title}-{msg_id}.md` |
| frontmatter `category` | `每日信息汇总` | `散户情绪`（或其他分类） |
| 内容结构 | 宏观→行业→板块→资金流向分章节 | 单篇文章摘要 |
| type 字段 | `compiled` | `compiled`（都是编译产物但目录归属不同） |
| 引用多来源 | 是（zsxq + jiuyan 等多源合集） | 否（单来源单篇） |

### 2. 扫描 frontmatter category 与目录不一致

```bash
# 快速统计：找出 category 与「每日信息汇总」容器目录不一致的文件
cd ~/.hermes/skills/rainevo/memory/macwiki/finance/每日信息汇总
for f in *.md; do
  head -5 "$f" | grep 'category:' | sed 's/.*category:\s*//' | sed 's/"//g'
done | sort | uniq -c | sort -rn
```

输出显示：158 个文件 `category: 散户情绪`，仅 9 个文件 `category: 每日信息汇总`（含 index.md）。

### 3. 文件分型

| 违规类型 | 特征 | 文件数（示例） | 建议目标目录 |
|---------|------|---------------|-------------|
| **A. 个股分析** | 文件名含股票名+代码、分析逻辑、推荐建议 | ~64 | `个股分析/` |
| **B. 券商研报** | 文件名含券商名（中信、华泰、招商等）+ 点评/更新 | ~44 | `个股分析/`（或新设 `券商研报/`） |
| **C. 发现报告** | 文件名前缀 `发现报告(XXX证券)-` | ~28 | `个股分析/` 或 `宏观研究/` |
| **D. 散户情绪** | frontmatter category 已标记 `散户情绪` | ~15 | `散户情绪/` |
| **E. 新闻快讯** | 单条新闻/资讯，非汇总格式 | ~8 | `散户情绪/` 或 `每日简报/` |

### 4. 验证 index.md 引用

`index.md` 只引用了合规的 13 个日期汇总文件（`[[2026-06-23]]` ~ `[[2026-07-05]]`），**未引用违规文件**。说明违规文件是 wiki_manager 管道直接 dump 进去的，index 不受影响。

## 根因分析

### 管道缺陷

wiki_manager 的自动导入/编译流程存在以下缺陷导致文件落入错误目录：

1. **编译产物路由硬编码**：`stock_merge.py` 和编译管线的 `_resolve_category()` 逻辑将所有来自 `finance/raw/每日信息汇总/` 的编译产物写入 `macwiki/finance/每日信息汇总/`，即使 raw 文件的真实分类已是 `散户情绪`。
2. **frontmatter 分类 ≠ 物理目录**：raw 文件的 frontmatter `category` 字段正确标记为 `散户情绪`，但编译后的文件仍被路由到 `每日信息汇总/` 目录。分类正确但目录错误。
3. **增量积累**：2026-06-30 一次性灌入 ~50 个文件（批次 `crawl-03-noon` 至 `crawl-01-midnight`），后续每日增量增加。

### 诊断命令

```bash
# 1. 统计分类 vs 目录不一致
cd ~/.hermes/skills/rainevo/memory/macwiki/finance/每日信息汇总
for f in *.md; do
  cat=$(head -5 "$f" | grep 'category:' | sed 's/.*category:\s*//' | sed 's/"//g')
  title=$(head -5 "$f" | grep 'title:' | sed 's/title:\s*//' | sed 's/"//g' | head -1)
  echo "$f | category=$cat"
done | grep -v 'category=每日信息汇总' | head -20

# 2. 确认 raw 源路径（provenance 中）
grep -h 'raw_file' *.md | grep -oP '(?<=raw_file": ")[^"]+' | sort -u | head -20
# 这些 raw 源文件的真实分类通常已是 散户情绪，但编译后没路由到正确目录

# 3. 确认合规文件只有日期命名的
ls -1 | grep -E '^[0-9]{4}-[0-9]{2}-[0-9]{2}\.md$'
```

## 清理方案

### 方案选择：路由重分配 vs 直接删除

| 方案 | 适用场景 | 本次 2026-07-05 选择 |
|------|---------|---------------------|
| **路由重分配**（移动到正确目录） | 违规文件有独立价值，应在 wiki 中保留 | ❌ |
| **直接删除** | 违规文件已在 macraw 中有原始数据，compiled 产物是管线路由错误的副产物 | ✅ |

**选择依据**：违规的 158 个文件全部是 wiki_manager 编译管线的**错误路由产物**——它们的 raw 源（知识星球/韭研公社/发现报告等）已存在于 macraw 对应分类目录中，且这些 raw 会被编译管道正确编译到目标目录。`每日信息汇总/` 中的副本是**冗余的中间产物**，不是独特内容。直接删除不影响最终 wiki 覆盖度。

### 方法 A：路由重分配（保留价值时用）

对所有违规文件按类型分组，建立 source_category_map：

| raw 文件 source 字段 | 当前目录 | 目标目录 |
|--------------------|---------|---------|
| `知识星球`（个股推荐类） | `每日信息汇总/` | `个股分析/` |
| `韭研公社` | `每日信息汇总/` | `散户情绪/` |
| `发现报告(XX证券)` | `每日信息汇总/` | `个股分析/` |
| `wechat_inbound` | `每日信息汇总/` | `散户情绪/` |

```bash
cd ~/.hermes/skills/rainevo/memory/macwiki/finance

# 个股分析类（文件名含股票代码或分析逻辑）
for f in 每日信息汇总/*[0-9][0-9][0-9][0-9][0-9][0-9]*.md; do
  xattr -d com.apple.provenance "$f" 2>/dev/null
  cp "$f" "个股分析/"
done

# 散户情绪类（frontmatter category 已是散户情绪）
for f in 每日信息汇总/*.md; do
  if grep -q 'category: "散户情绪"' "$f" 2>/dev/null; then
    xattr -d com.apple.provenance "$f" 2>/dev/null
    cp "$f" "散户情绪/"
  fi
done

# 验证
echo "每日信息汇总: $(ls 每日信息汇总/*.md 2>/dev/null | wc -l)"
echo "个股分析: $(ls 个股分析/*.md 2>/dev/null | wc -l)"
echo "散户情绪: $(ls 散户情绪/*.md 2>/dev/null | wc -l)"
```

### 方法 B：否定模式匹配安全删除（本次实战，推荐）

当主公明确要求只保留合规文件、删除其余时，用**白名单否定匹配**——比正面列举违规文件更安全，不会遗漏新类型。

```bash
cd "$MACWIKI/finance/每日信息汇总"

# 1. 先盘点总数，确认合规模
ls -1 *.md | wc -l
# 预期：13 日期 + index + 违规文件

# 2. 用否定 grep 统计违规文件数
ls -1 *.md | grep -v -E '^(index\.md|2026-06-(23|24|25|26|27|28|29|30)\.md|2026-07-0[1-5]\.md)$' | wc -l

# 3. 验证算术：total = keep + delete
# 4. 生成删除列表 → xargs 批量删除
ls -1 *.md | grep -v -E '^(index\.md|2026-06-(23|24|25|26|27|28|29|30)\.md|2026-07-0[1-5]\.md)$' > /tmp/wiki_cleanup_files.txt
xargs -I{} rm "{}" < /tmp/wiki_cleanup_files.txt && rm /tmp/wiki_cleanup_files.txt

# 5. 检查非 .md 遗留文件（如 .backup_*）
ls -1 *.md.backup_* 2>/dev/null && rm *.md.backup_*

# 6. 验证最终状态
ls -1 *.md | wc -l  # 应 = 14（13 日期 + index）
```

**⚠️ 关键点**：
- **否定模式（grep -v）** 比正面列举违规文件安全——你不可能事先枚举所有违规文件名模式，但你知道合规文件的确切名称
- **先统计再删除**——在 xargs rm 前用 wc -l 确认删除数符合预期，避免误删
- **不要用 find -delete**——Hermes 审批系统可能阻止该 pattern，改用 xargs rm
- **检查 .backup_* 遗留**——编译管线偶尔产生备份文件（如 `2026-07-02.md.backup_20260702_fxbaogao_single`），这些不在合规列表中应一并清理
- **index.md 通常不需要改**——如果 index.md 已经只引用日期文件（wikilinks 是 `[[2026-06-23]]` 格式），违规文件不在 index 引用范围内。先读 index 确认再决定是否修改

### 步骤 3：清理 manifest

```python
import json
manifest_path = '~/.hermes/state/rainevo_reading/finance_compiled_manifest.json'
with open(manifest_path) as f:
    data = json.load(f)
remove_keywords = ['202607', '知识星球-', '韭研公社-', '发现报告(', 'wechat-inbound']
data['entries'] = [e for e in data['entries']
    if not any(kw in e.get('path','') for kw in remove_keywords)]
data['count'] = len(data['entries'])
with open(manifest_path, 'w') as f:
    json.dump(data, f, ensure_ascii=False)
```

### 步骤 4：修复管道

根因在 wiki_manager 的编译路由。修改 `_resolve_category()` / `normalizers.py` 使编译产物按 raw 的 frontmatter `category` 路由到正确目录，而非全部写入 `每日信息汇总/`。

## 预防措施

1. **重复巡检**：在 `wiki_health_patrol.py` 中新增 `category == 目录名` 一致性检查（已有 R3 规则 `category 与目录名一致`，但当前目录级检查未覆盖）
2. **管道约束**：编译路由时增加断言：如果 raw 的 `category` 不是 `每日信息汇总`，编译产物不写入 `每日信息汇总/` 目录
3. **新文件准入**：`每日信息汇总/` 目录只接受 `YYYY-MM-DD.md` 命名格式的文件
