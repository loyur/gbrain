# Wiki 修复工具（2026-07-02 第一批落地）

2026-07-02 wiki 修复第一批（P0/P2/P5）新增 / 改造了以下工具，用于 wiki 编译管道维护。

## fix_wikilinks.py — 断裂 wikilink 修复工具

**路径**: `~/.hermes/scripts/rainevo_reading/fix_wikilinks.py`

修复 macwiki 下已编译 .md 文件中的断裂 wikilink（指向不存在的 raw 路径等）。

### 使用方法

```bash
# dry-run（默认模式，只输出修改计划不修改文件）
python3 ~/.hermes/scripts/rainevo_reading/fix_wikilinks.py

# 实际执行（备份原文件，加 .bak.wikilink 后缀）
python3 ~/.hermes/scripts/rainevo_reading/fix_wikilinks.py --apply
```

### 修复规则

1. 扫描 `[[domain/raw/xxx]]` 格式的 wikilink
2. 如果 `macwiki/domain/xxx.md` 存在 → 改写为 `[[domain/xxx|xxx]]`
3. 如果不存在 → 删除 wikilink 标记，保留纯文本（链接文字）

### 2026-07-02 实测结果

| 指标 | 数值 |
|------|------|
| 扫描文件数 | 3,593 |
| 含断裂链接的文件 | 960 |
| 找到的断裂链接 | 9,450 |
| 修复为正常链接 | 5,578 |
| 保留为纯文本 | 3,872 |

### 注意事项

- 备份文件后缀 `.bak.wikilink`，单次全量修复后可按需清理
- 支持白名单（不修改某些文件）
- macwiki 路径硬编码默认值，可通过脚本内变量调整

## finance_manifest.py — 多域 manifest 生成（已改造）

**路径**: `~/.hermes/scripts/rainevo_reading/finance_manifest.py`

改造后支持 `--domain` 参数，从单域（finance）扩展为多域 manifest 生成。

### 使用方法

```bash
# 默认（finance 域，向后兼容）
python3 ~/.hermes/scripts/rainevo_reading/finance_manifest.py

# 指定域
python3 ~/.hermes/scripts/rainevo_reading/finance_manifest.py --domain ai       # AI 域
python3 ~/.hermes/scripts/rainevo_reading/finance_manifest.py --domain finance   # 金融域
python3 ~/.hermes/scripts/rainevo_reading/finance_manifest.py --domain reading   # 阅读域
python3 ~/.hermes/scripts/rainevo_reading/finance_manifest.py --domain raw       # raw 源扫描
python3 ~/.hermes/scripts/rainevo_reading/finance_manifest.py --domain all       # 依次扫描 ai + finance + reading

# 输出到 stdout（不写 state 文件）
python3 ~/.hermes/scripts/rainevo_reading/finance_manifest.py --domain ai --json | head
```

### 输出路径

输出文件位于 `~/.hermes/state/rainevo_reading/{domain}_compiled_manifest.json`。

### 3-Tier 路径解析（不变）

1. Env var (`RAINEVO_MACWIKI_FINANCE_DIR` / `FINANCE_COMPILED_DIR`)
2. State file (`state/rainevo_reading/finance_paths.json` 的 `finance_dir`)
3. Default (`WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/{domain}"`)

### 2026-07-02 验证结果

| --domain | 条目数 |
|----------|--------|
| ai | 176 |
| finance（默认） | 3,365 |
| reading | 39 |
| raw | 35,540 |

## classify_temp_dirs.py — 暂存目录归类脚本（P1 产物）

**路径**: `~/.hermes/scripts/rainevo_reading/classify_temp_dirs.py`

对 `macraw/finance/` 下的暂存目录文件按关键词匹配规则自动添加 `category` 字段到 YAML frontmatter。

### 分类规则摘要

| 文件特征 | category |
|----------|----------|
| 文件名含 `cls-` | `news-flash` |
| `eastmoney-link-` + 宏观关键词 | `宏观研究` |
| `eastmoney-link-` + 其他 | `研报` |
| 文件名含 `daily-news` | `每日信息汇总` |
| 含个股代码或简称 | 按内容判断 |
| `zsxq` / `韭研` | 按主题分流 |
| 其余 | `news-flash` |

### 使用方式

```bash
python3 ~/.hermes/scripts/rainevo_reading/classify_temp_dirs.py --dir 宏观分析
python3 ~/.hermes/scripts/rainevo_reading/classify_temp_dirs.py --dir 市场热点
python3 ~/.hermes/scripts/rainevo_reading/classify_temp_dirs.py --dir 其他新闻 --bulk news-flash
```

### 验证命令

```bash
grep -r "^category:" macraw/finance/<目录>/ | sort | uniq -c | sort -rn
grep -r "category: uncertain" macraw/finance/<目录>/ | wc -l
```

## filter_zsxq.py — 知识星球/雪球 NLP 内容筛选（P3）

**路径**: `~/.hermes/scripts/rainevo_reading/filter_zsxq.py`

对知识星球（16445 篇）和雪球（174 篇）的 raw .md 文件进行基于关键词 + 启发式规则的自动筛选，区分\"待编译\"高价值内容和\"已跳过\"低价值内容。

### 筛选规则

**保留条件（任一匹配即保留）：**
- 含关键词：调研、纪要、业绩、目标价、评级、机构、深度研究、推荐、景气度、估值、订单、扩产、量产、出货量、催化剂等（约 20 个）
- 含 A 股个股代码（`6位.SH/SZ/BJ`）且正文 >200 字
- 含目标价/涨跌幅/评级等指标数据

**跳过条件：**
- 纯段子/情绪化内容（哈/笑/无语/666 等）
- 正文不足 50 字
- 未匹配任何保留条件

### 使用方法

```bash
# 扫描知识星球目录（默认）
python3 ~/.hermes/scripts/rainevo_reading/filter_zsxq.py

# 扫描雪球目录
python3 ~/.hermes/scripts/rainevo_reading/filter_zsxq.py --dir ~/.hermes/skills/rainevo/memory/macraw/finance/雪球 --prefix 雪球

# 仅看统计不写文件
python3 ~/.hermes/scripts/rainevo_reading/filter_zsxq.py --summary

# 逐文件详情
python3 ~/.hermes/scripts/rainevo_reading/filter_zsxq.py --verbose
```

### 输出文件

位于 `~/.hermes/state/rainevo_reading/zsxq_filter/`：

| 文件 | 内容 |
|------|------|
| `筛选_待编译_{prefix}.txt` | 每行一个文件路径 + 保留原因 |
| `筛选_已跳过_{prefix}.txt` | 每行一个文件路径 + 跳过原因 |
| `筛选_汇总_{prefix}.json` | 统计汇总（总数/待编译/已跳过/占比） |

### 2026-07-02 实测结果

| 来源 | 总数 | 待编译 | 已跳过 | 保留率 |
|------|------|--------|--------|--------|
| 知识星球 | 16,445 | 12,984 | 3,461 | **79.0%** |
| 雪球 | 174 | 92 | 82 | **52.9%** |

### 注意事项

- 实际编译由 cron `wiki_compile_router` 管线自动执行，filter 脚本仅提供筛选清单
- 如需人工审核筛选结果，检查 `筛选_已跳过_{prefix}.txt` 确认无漏杀
- 如需调整关键词，修改脚本顶部的 `KEEP_KEYWORDS` / `SKIP_KEYWORDS` 列表
- 75% 保留率意味着约 13K 篇知识星球内容有价值——cron 后续会增量编译，无需一次性全量处理
