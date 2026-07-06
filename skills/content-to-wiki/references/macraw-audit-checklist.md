# Macraw Audit — 原始内容库深度巡查清单

> 当主公要求「深度巡查 macraw」或「全面检查原始内容库」时使用。
> 涵盖目录结构、命名规范、frontmatter、重复检测、空文件、孤立文件、数据污染七维度检查。
> 与 `wiki-health-audit.md`（侧重 compiled 内容）互补。

## 核心原则

1. **先扫描，再出 plan**：不要凭印象写 plan。先 `find` / `ls` / 脚本采集全量数据，再逐项分析。
2. **结构式输出**：每个问题用 P0/P1/P2 分级，含问题描述 → 涉及路径 → 修复方案 → 执行步骤 → 推荐执行者。
3. **大部分脚本批量处理，玄武 agent 人工判定**：机械性工作（统计、rename、删除）用脚本；需要判断归类的交给玄武。

## 审计流程

### Phase 1: 数据采集（可并行完成）

```bash
# 1. 总览：文件数、目录结构
find <macraw_path> -type f -not -name '.DS_Store' | wc -l
find <macraw_path> -type d | sort

# 2. 空文件/极短文件（<200 字节）
find <macraw_path> -type f -size -200c -not -name '.DS_Store' -not -name '.gitignore'

# 3. 中文命名文件/目录（核心检查）
find <macraw_path> -name '*[一-龥]*' -not -name '.DS_Store' | wc -l
find <macraw_path> -maxdepth 1 -name '*[一-龥]*' -not -name '.DS_Store'

# 4. 同名文件（近似重复检测）
find <macraw_path> -type f -not -name '.DS_Store' -not -name '.gitignore' -exec basename {} \; | sort | uniq -c | sort -rn | head -30

# 5. 根目录孤立文件
ls -la <macraw_path>/*.* 2>/dev/null

# 6. Nutstore 同步残留
find <macraw_path> -name '*.nutstore-sync*'

# 7. 非 .md 文件
find <macraw_path> -type f -not -name '*.md' -not -name '.DS_Store' -not -name '.gitignore'
```

### Phase 2: 问题识别

按以下 7 个维度逐项检查采集结果：

1. **命名规范** — 中文汉字在文件名/目录名中的蔓延
2. **数据污染** — nutstore 残留、无效代码文件、错误格式附件
3. **目录结构** — 根目录孤立文件、raw/ 镜像结构冗余、歧义目录名
4. **重复/近似重复** — 同名不同路径、raw vs raw/ 副本
5. **Frontmatter 完整性** — 必填字段缺失、schema 不统一
6. **空/极短文件** — 仅 frontmatter 无正文
7. **session 堆积** — 过期 hermes-session 存档未清理

### Phase 3: 输出 Plan

格式：P0（阻断）→ P1（质量）→ P2（优化）

每个 item 包含：
- **问题描述**：现象 + 数据支撑
- **涉及路径**：精确路径
- **严重程度**：P0/P1/P2 + 原因
- **修复方案**：具体怎么改
- **执行步骤**：1/2/3/… 可操作步骤
- **推荐执行者**：青龙（脚本）/ 玄武（人工判定）/ 批量脚本

## 检查项详解

### 1️⃣ 命名规范检查

macraw 中的文件/目录名**应使用英文或拼音**，避免汉字。

**已知风险**：Rainevo MCP `put_page` 的自动 tag reconciliation 在含中文汉字的 slug 下会报 `addTag failed: page not found`。

**检查命令**：
```bash
# 中文文件名计数
find <macraw_path> -name '*[一-龥]*' -not -name '.DS_Store' | wc -l

# 中文目录名清单
find <macraw_path> -type d -name '*[一-龥]*' | sort
```

**常见发现**：
- `finance/个股分析/` `finance/宏观研究/` `finance/散户情绪/` 等全中文子目录
- `stock/002475/002475.SZ-立讯精密.md` 文件名含中文
- `ai/AI技术与模型/` `ai/记忆系统/` `ai/自动进化/` 等中文目录

**修复方案**：
1. 目录名改为英文/pinyin（如 `个股分析/` → `stock-analysis/`）
2. 文件名改为英文 slug（如 `002475.SZ-立讯精密.md` → `002475.sz-lixun-precision.md`）
3. 建立别名映射表供编译 pipeline 引用

**⚠️ Pitfall**：35K+ 文件的大规模 rename 需要先在只读模式输出 rename 映射表，审核后再执行。

### 2️⃣ 数据污染检查

#### Nutstore 同步残留

```bash
find <macraw_path> -name '*.nutstore-sync*' -type f
```
**处理**：直接 `-delete`。这些文件是 Nutstore 同步生成的临时/冲突副本。

#### 无效股票代码

`finance/stock/` 目录按 6 位代码分组。验证代码合法性的规则：
- A 股代码前缀：`00`（深主板）、`30`（创业板）、`60`（沪主板）、`68`（科创板）、`92`/`83`/`87`（北交所）
- 非 6 位数字、或前缀不属于上述规则的 → 无效代码

**常见无效代码**：
- 指数代码如 `399976.SZ-沪深300.md`、`698900.SH-有色金属ETF.md`
- 伪造代码如 `006400.SZ-宁德时代.md`（宁德时代是 300750）
- 非标准格式如 `100031.SZ-1）智驾芯片.md`

**处理**：无效代码文件移入 `stock/archive/` 或按内容归类到其他目录。

#### ETF/指数混入

```bash
find <macraw_path>/finance/stock -name '*ETF*' -o -name '*指数*'
```
**处理**：ETF 文件移出 stock/，放入 `finance/ETF/` 或类似独立目录。

### 3️⃣ 目录结构检查

#### 根目录孤立文件

检查 `<macraw_path>/` 下是否有：
- 预期：`CHANGELOG.md`、`index.md` 等元文件
- 非预期：内容文件直接堆在根目录

**常见发现**：`finance/2026-06-28-MLCC-调研纪要.md` — 调研纪要应归入 `个股分析/` 或独立 `研报纪要/` 目录。

#### raw/ 镜像结构冗余

<!-- 2026-07-06 路径已迁移至 daily-info/，此处为历史记录 -->
检查 `<macraw_path>/ai/raw/` 和 `<macraw_path>/finance/raw/` 是否与顶层目录存在结构重复。

**常见模式**：
- `macraw/ai/raw/AI技术与模型/` ↔ `macraw/ai/AI技术与模型/`
- `macraw/ai/raw/hermes-session/2026-06-2*/` — 原始 session 转储
- `macraw/finance/raw/个股分析/` ↔ `macraw/finance/个股分析/`
- `macraw/finance/raw/宏观研究/` ↔ `macraw/finance/宏观研究/`

**决策原则**：
- "raw/" 语义是**临时/未处理素材**暂存区，处理完后应移入顶层分类目录或删除
- 若内容与顶层目录完全重复 → 清理 raw/ 副本
- 若仅 raw/ 中有（尚未处理）→ 移入顶层后再清理 raw/

#### 歧义目录

检查是否有名称相近、容易混淆的目录对。

**常见发现**：`finance/宏观分析/` vs `finance/宏观研究/` — 名称相似度极高。

**决策**：
- 内容有明确边界（观点评论 vs 数据研报）→ 保留差异化命名
- 无边界 → 合并为一个

### 4️⃣ 重复/近似重复检测

```bash
# 同名文件统计
find <macraw_path> -type f -not -name '.DS_Store' -not -name '.gitignore' -exec basename {} \; | sort | uniq -c | sort -rn | head -50
```

**常见发现**：
- `index.md` 出现多次（每个子目录都有）
- `券商研报-行业-*.md` 类文件 3 份（跨不同子目录）
- `主会话路由铁律-*.md`、`三策略决策反馈闭环.md` 等各 2 份

**深入排查**（对同名文件做 MD5 比对）：
```bash
# 生成 MD5 对比报告
find <macraw_path> -type f -name '<可疑同名文件>' -exec md5 {} \;
```

**处理原则**：
- 完全一致（MD5 相同）→ 保留原始位置一份，删除其余
- 内容有更新 → 保留最新版本，标注版本关系

### 5️⃣ Frontmatter 完整性检查

#### 标准 macraw frontmatter schema

```yaml
# 必填
title: string
type: "raw"
created|date: YYYY-MM-DD or ISO datetime
source: string

# 可选
domain: string        # ai / finance / reading
category: string
tags: [string, ...]
related_stocks: [string, ...]  # finance 特有
original_url: string
```

#### 检查方法

抽样检查 + 脚本统计缺失率：

```bash
# 统计无 frontmatter 的文件（首行不是 ---）
find <macraw_path> -name '*.md' -not -name '.DS_Store' | while read f; do
  first=$(head -1 "$f")
  if [ "$first" != "---" ]; then
    echo "NO_FM: $f"
  fi
done
```

**常见不一致**：
- `finance/个股分析/` 中部分文件缺 `domain` 字段
- `finance/stock/` 使用 `source/group/pub_date/msg_id/stock_code/stock_name` 结构（与其他目录不同）
- `ai/knowledge-*` 文件使用 `pageType: source` 的 non-standard 格式（可能是旧版导入遗留）

**建议**：先定义 schema，再用脚本补全缺失字段（dry-run + 审核后批量写回）。

### 6️⃣ 空/极短文件检查

```bash
# <200 字节的文件
find <macraw_path> -type f -size -200c -name '*.md'

# body 长度 <100 字符（排除 frontmatter）
# 用 awk 统计 frontmatter 之后的内容长度
find <macraw_path> -name '*.md' | while read f; do
  body=$(awk '/^---$/ {c++; next} c>=2 {print}' "$f" | wc -c | tr -d ' ')
  [ "$body" -lt 100 ] && echo "$body $f"
done
```

**处理**：
- 仅 frontmatter 无正文 → 删除（占位文件）或补充 TODO 标记
- < 50 字节 → 删除
- 50-200 字节 → 检查是否有实质内容

### 7️⃣ Session 存档堆积检查

`macraw/ai/hermes-session/` 按日期存储 Hermes 会话转储。这些是原始、未过滤的 AI 会话记录，内容膨胀快、价值衰减快。

**检查命令**：
```bash
du -sh <macraw_path>/ai/hermes-session/
ls <macraw_path>/ai/hermes-session/ | sort
```

**清理策略**：
- 保留最近 7 天
- 7-25 天的 → 可选压缩摘要后保留
- > 25 天的 → 删除
- 设置 cron 定期清理

## 报告输出格式

### Executive Summary（1-2 句）
`macraw 总体健康度：[健康/需关注/异常]。关键问题：[N] 项 P0，[N] 项 P1，[N] 项 P2。`

### 问题详表

| ID | 优先级 | 问题 | 类别 | 涉及文件数 | 预计工作量 |
|----|--------|------|------|-----------|-----------|
| raw-01 | P0 | 中文 slug 违规 | 命名 | 35K | XL |
| raw-02 | P0 | 数据污染 | 质量 | ~10-50 | S |
| ... | ... | ... | ... | ... | ... |

### 逐项明细

每个 item：
```
### raw-NN：[问题名]
- **优先级**：P0/P1/P2
- **描述**：...
- **路径**：...
- **修复**：...
- **步骤**：1. 2. 3.
- **执行者**：青龙/玄武/脚本
```

## 已知 Pitfalls

1. **35K+ 中文命名文件数量庞大**：P0-raw-01 的批量 rename 是最大工作量。建议按领域分批次（先 finance/，再 ai/，最后 reading/），每批完成后验证 pipeline 不中断。

2. **macOS case-insensitive 文件系统陷阱**：`AI技术与模型` 和 `ai技术与模型` 在 macOS 上可能是同一个目录。rename 前必须确认物理目录状态。

3. **Nutstore 残留可能在任何目录**：不限于 stock/。全量 `find -name '*.nutstore-sync*'` 后再删除。

4. **frontmatter 修复需要 YAML-safe 操作**：用 Python `ruamel.yaml` 而非 sed/awk 改写，避免破坏 frontmatter 格式。

5. **不要一次性删除**：先输出报告，玄武审核，再批量执行。脚本先 `--dry-run`。

## 参考

- 目录结构参考：`references/macraw-macwiki-directories.md`
- Compiled 侧审计：`references/wiki-health-audit.md`
- 执行者派工参考：`hermes-routing-brain` skill（难度判定和角色选择）
