---
name: supremeformless-data-hygiene
description: macraw/ 数据卫生 — Nutstore 残留清理、证券代码合法性校验、ETF/指数归档、空文件检测、跨目录同名 MD5 重复清理、野目录治理（finance 下非 raw/ 目录归并）。定期数据质量巡检。
---

# Data 数据卫生

`macraw/finance/stock/` 目录按 6 位证券代码建子目录存放个股原始 .md 文件。本 skill 负责定期卫生巡检。

## 触发条件

- 主公要求清理/巡检 macraw/finance/stock/ 目录
- 主公要求扫描 macraw/ 同名重复文件 / MD5 冗余清理
- 主公要求治理 macraw/finance/ 下的野目录（非 raw/ 子目录）
- 数据采集后发现异常代码或截断文件
- 定期数据质量巡检（建议月度）

## 检查项

### 1. Nutstore 同步残留

```bash
find macraw/finance/stock/ -name '*.nutstore-sync*' -o -name '*.download'
```

有输出则删除（Nutstore 同步客户端产生的冲突/下载残留文件）。

### 2. 证券代码合法性校验

子目录名必须是合法沪深 6 位代码。校验规则（前两位前缀）：

| 交易所 | 合法前缀 |
|--------|----------|
| SZ（深交所） | 00、30、08、12、15、18、20、39、92、98 |
| SH（上交所） | 60、68、90、11、50、56、58、88 |

**校验脚本**：

```bash
cd macraw/finance/stock
for dir in */; do
  code=$(basename "$dir")
  [[ "$code" == _* ]] && continue
  [[ ! "$code" =~ ^[0-9]{6}$ ]] && continue
  prefix2="${code:0:2}"
  valid=0
  for p in 00 30 08 12 15 18 20 39 92 98 60 68 90 11 50 56 58 88; do
    [[ "$prefix2" == "$p" ]] && valid=1 && break
  done
  [ $valid -eq 0 ] && echo "INVALID: $code"
done
```

不合规代码归档：

```bash
mkdir -p macraw/finance/stock/_invalid_archive
mv macraw/finance/stock/<invalid_code> macraw/finance/stock/_invalid_archive/
```

### 3. ETF/指数代码归档

399xxx（国证指数）、5xxxxx（ETF）等非个股代码混入时归档：

```bash
mkdir -p macraw/finance/stock/_etf_archive
mv macraw/finance/stock/<etf_code> macraw/finance/stock/_etf_archive/
```

### 4. 空/极短文件检测

扫描所有 .md 文件，排除 frontmatter 后 body <100 字符的为截断/空文件：

```python
import os, re
for dirpath, _, filenames in os.walk('macraw/finance/stock/'):
    for f in filenames:
        if not f.endswith('.md'): continue
        fp = os.path.join(dirpath, f)
        try:
            with open(fp) as fh:
                content = fh.read()
            body = re.sub(r'^---\n.*?\n---\n', '', content, count=1, flags=re.DOTALL).strip()
            if len(body) < 100:
                print(f'{fp} (body_len={len(body)})')
        except Exception as e:
            print(f'{fp} ERROR: {e}')
```

**处理原则**：极短文件通常为截断的采集内容（如韭研公社同一 msg_id 批量截断），需在采集侧修复后补充或删除。**不要直接删除原始数据文件**。

## 输出报告格式

每次巡检输出汇总：

```
| 检查项 | 结果 |
|--------|------|
| Nutstore 残留文件 | N 个已删除 |
| 无效证券代码 | N 个已归档 → _invalid_archive/ |
| ETF/指数代码 | N 个已归档 → _etf_archive/ |
| 极短文件 | N 个（列出路径） |
| 剩余有效个股目录 | N |
```

## 陷阱

- **920xxx 是北交所代码**，不在沪深合法前缀列表内，应归档到 `_invalid_archive/`
- **截断文件是采集侧 bug**，不是目录卫生问题；修采集流程后应补数据，而非删文件
- 归档目录（`_invalid_archive/`、`_etf_archive/`）是 `_*` 前缀，扫描时自动跳过

### 5. 跨目录同名重复检测

扫描 `macraw/` 全目录下同名 .md 文件，MD5 比对后分类处理：

```bash
cd ~/.hermes/skills/rainevo/memory/macraw
# 找出同名文件
find . -name "*.md" -type f | sed 's|.*/||' | sort | uniq -d
```

对每组同名文件计算 MD5 + mtime + size：

```bash
find . -name "<filename>" -type f | while read f; do
  md5=$(md5 -q "$f")
  mtime=$(stat -f "%Sm" -t "%Y-%m-%d %H:%M:%S" "$f")
  size=$(stat -f "%z" "$f")
  echo "  MD5=$md5  SIZE=$size  MTIME=$mtime  PATH=$f"
done
```

**分类处理原则**：

| 情况 | 处理 |
|------|------|
| MD5 完全相同 | 保留最新 mtime 版本，删除其余 |
| `type: redirect` + `status: deprecated` | 直接删除（已迁移标记） |
| 同源不同版本（同 title/source_memory_id） | 保留最新版本，删除旧版 |
| raw vs compiled（编译管线不同阶段） | **保留全部** — 是正常管线产物，非冗余 |
| 不同 category 目录下同名 | **保留全部** — 不同分类下的独立内容 |
| 各目录 `index.md` | **保留全部** — 合法目录索引 |

**陷阱**：

- `finance/方法论/` 是 raw input，`finance/交易规则/` 是 compiled output——同名的两者是编译管线上下游关系，**不是冗余**
- `券商研报-*` 在宏观分析/每日信息汇总/政策三个目录下散布是历史分类问题，各有独立内容
- 删除前必须读 frontmatter 确认 `type`、`status`、`provenance`，不能只看文件名
- 个股文件跨目录（个股分析 vs archive vs 宏观分析）通常是不同分析报告

### 6. macraw/finance/ 野目录治理

`macraw/finance/` 下的合法目录**只有 `raw/`**。所有文件必须归入 `raw/<分类>/` 子目录。分类权威来源：`~/.hermes/config/wiki_classification.yaml` → `domain_categories.finance`。

**触发条件**：主公要求清理 macraw/finance/ 下的野目录，或巡检发现 `macraw/finance/` 下存在 `raw/` 之外的目录。

**标准流程**：

```bash
# Step 1: 确认合法分类集
cat ~/.hermes/config/wiki_classification.yaml | grep -A50 domain_categories

# Step 2: 列出当前所有一级子目录 + 文件数
for d in macraw/finance/*/; do
  cnt=$(find "$d" -name '*.md' | wc -l | tr -d ' ')
  echo "$(basename "$d"): $cnt"
done

# Step 3: 确认 raw/ 子目录齐全（补建缺失）
# 合法集：AI算力, 个股分析, 交易规则, 周期行业, 宏观研究, 政策,
#         散户情绪, 新能源, 方法论, 每日信息汇总, 每日简报,
#         消费医药, 金融地产, 高端制造, archive
mkdir -p macraw/finance/raw/{交易规则,周期行业,政策,新能源,方法论,每日简报,消费医药,高端制造,archive}

# Step 4: 迁移（按映射关系 cp -n，不覆盖已有）
# 大文件量（>1000）用 find + xargs -0 批量：
find <source>/ -name '*.md' -print0 | xargs -0 -I {} cp -n {} raw/<target>/

# Step 5: 验证文件到位后再 rm -rf 源目录
```

**映射参考**（英文野目录 → 合法中文分类）：

| 野目录名 | → raw/ 目标 |
|---------|------------|
| stock-analysis, stock | 个股分析 |
| daily-digest | 每日信息汇总 |
| macro-research | 宏观研究 |
| policy | 政策 |
| trading-rules | 交易规则 |
| retail-sentiment, market-hotspots | 散户情绪 |
| consumer-healthcare | 消费医药 |
| cyclical-industries | 周期行业 |
| new-energy | 新能源 |
| methodology | 方法论 |
| macro-analysis | archive/macro-analysis（compiled 文件，非 raw） |
| other-news | archive/other-news（未分类新闻） |
| zsxq, xueqiu | archive/zsxq, archive/xueqiu（数据源文件） |
| concept-stock | archive/concept-stock（概念研报） |
| daily-info/* | 各子目录按分类名 merge 到 raw/ 对应子目录 |

**陷阱**：

- **`raw/` 内部也会出现中英文重复目录**（如 `stock-analysis/` 和 `个股分析/` 同存）。先合并英文→中文（`cp -n`），确认无遗漏再删英文目录
- **`cp -n` 不覆盖已存在同名文件**，文件名 100% 重叠时 cp 会静默跳过——这是正确行为，不是错误。验证方法：`comm -12 <(ls src/ | sort) <(ls dst/ | sort) | wc -l`
- **大文件量（>5000）用 `find ... -print0 | xargs -0`**，不要 `cp *.md`（参数列表过长）也不要 shell glob 展开
- **`macro-analysis/` 下的文件大多是 `type: compiled`**，不是 raw 素材——不能混入 raw 分类子目录，应归档到 `archive/`
- **zsxq/xueqiu 是数据源标识符**，内容未按分类拆分——归档到 `archive/` 而非分类目录
- **删除前必须确认目标文件数 ≥ 源文件数**（`cp -n` 后对比 `find dst/ -name '*.md' | wc -l` vs 原始计数）
- **不修改 compiled 文件**——只操作 macraw/ 目录
- **散落的 .md 文件**（如 `index.md`、旧迁移遗留）→ `raw/archive/misc/`

### 7. raw/ 子目录内部卫生

raw/ 子目录合并后也可能出现中英文重复，需定期巡检：

```bash
cd macraw/finance/raw/
# 列出所有子目录
ls
# 检查是否有英文命名目录（非中文非 archive）
for d in */; do
  name=$(basename "$d")
  if [[ ! "$name" =~ [一-龥] ]] && [[ "$name" != "archive" ]]; then
    echo "SUSPECT: $d"
  fi
done
```

合并策略同上节：`cp -n` 到中文对应目录 → 验证 → `rm -rf`。

## 依赖

- 与 `supremeformless-data` 的数据采集流程联动：截断文件需采集侧修复
- 目录路径：`~/.hermes/skills/rainevo/memory/macraw/finance/`
- 分类配置：`~/.hermes/config/wiki_classification.yaml` → `domain_categories.finance`
- 全目录扫描路径：`~/.hermes/skills/rainevo/memory/macraw/`
