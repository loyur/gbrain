# Wiki 修复工具（2026-07-02 第一批落地）

2026-07-02 wiki 修复第一批（P0/P2/P5）新增 / 改造了以下工具，用于 wiki 编译管道维护。

## fix_wikilinks.py — 断裂 wikilink 修复工具

**路径**: `~/.hermes/scripts/rainevo_reading/fix_wikilinks.py`

修复 macwiki 下已编译 .md 文件中的断裂 wikilink（指向不存在的 raw 路径或跨仓库断裂链接）。

### 修复规则

1. 扫描 `[[domain/raw/xxx]]` / `[[macraw/xxx]]` / 指向不存在页面的 wikilink
2. 如果 `macwiki/domain/xxx.md` 存在 → 改写为 `[[domain/xxx|xxx]]`（修复）
3. 如果不存在 → 删除 wikilink 标记，保留纯文本（链接文字）（drop）

### ⚠️ 重要：脚本接口说明

| 意图 | 命令 | 说明 |
|------|------|------|
| **dry-run（预览）** | `python3 fix_wikilinks.py` | **无参数就是 dry-run**，`--dry-run` 不是有效参数 |
| **执行修复** | `python3 fix_wikilinks.py --apply` | 实际修改文件 |
| 白名单跳过 | `python3 fix_wikilinks.py --whitelist file1.md,file2.md` | 保护特定文件不改 |
| 单文件处理 | `python3 fix_wikilinks.py --file path/rel/to/macwiki` | 调试/局部修复 |

### 执行工作流

每次使用遵循四步流程：

```bash
# Step 1: 确认 Python 版本（脚本要求 3.10+）
python3 --version  # macOS 默认 3.9，需用 python3.11

# Step 2: dry-run 预览修改计划
python3.11 scripts/rainevo_reading/fix_wikilinks.py
# 输出含每个文件的逐行修改明细 + 汇总统计

# Step 3: 执行修复
python3.11 scripts/rainevo_reading/fix_wikilinks.py --apply

# Step 4: 验证——再次 dry-run 确认断裂链接数为 0
python3.11 scripts/rainevo_reading/fix_wikilinks.py
# 应输出 "没有发现断裂 wikilink！"
```

### 实测结果

#### 2026-07-02 首次全量修复

| 指标 | 数值 |
|------|------|
| 扫描文件数 | 3,593 |
| 含断裂链接的文件 | 960 |
| 找到的断裂链接 | 9,450 |
| 修复为正常链接 | 5,578 |
| 保留为纯文本 | 3,872 |

#### 2026-07-04 增量修复（新增 compiled 文件中的断裂链接）

| 指标 | 数值 |
|------|------|
| 扫描文件数 | 3,773（+180） |
| 含断裂链接的文件 | 299 |
| 找到的断裂链接 | 781 |
| 修复为正常链接 | 9（`ai/raw/...` → `ai/...`，目标文件存在） |
| 保留为纯文本 | 772（多数为 `finance/raw/...` 和 `macraw/...`） |
| 二次验证 | 0 残留断裂链接 ✅ |

### 典型断裂链接分布

| 模式 | 目标是否可修复 | 说明 |
|------|-------------|------|
| `[[finance/raw/每日信息汇总/xxx.md]]` | ❌ 大部分 drop | raw 源文件在 macraw 仓库，macwiki 中无 compiled 对应文件 |
| `[[finance/raw/宏观研究/xxx.md]]` | ❌ 大部分 drop | 同上 |
| `[[finance/raw/AI算力/xxx.md]]` | ❌ 大部分 drop | 同上 |
| `[[ai/raw/hermes-session/2026-06-11/xxx]]` | ❌ drop | hermes session 日志未编译到 macwiki |
| `[[ai/raw/经验沉淀/xxx]]` | ❌ drop | raw 经验结晶文件未在 ai/ 下有 compiled 副本 |
| `[[ai/raw/AI技术与模型/xxx]]` | ✅ 可修复 | 目标 compiled 文件存在（如 `ai/AI技术与模型/xxx`） |
| `[[macraw/reading/xxx]]` | ❌ drop | macraw 阅读 raw 未编译到 reading/ |

### 注意事项

- **Python 版本**：脚本使用 `str | None` 语法（PEP 604，Python 3.10+）。macOS 默认 Python 3.9 会报 `TypeError`。必须用 `python3.11` 或更高版本。
- **备份文件**：每次 `--apply` 会在同目录创建 `.bak.wikilink` 备份（每个修改文件一个）。300 个文件产生 300 个备份。可按需批量清理：`find ~/.hermes/skills/rainevo/memory/macwiki -name '*.bak.wikilink' -type f -delete`
- **扫描耗时**：3773 文件扫描约 2 分钟（取决于文件大小和链接密度）
- **不涉及 git**：macwiki 在 `.gitignore` 中排除，修改后无需 git add/commit
- **支持白名单**：通过 `--whitelist` 跳过特定文件
- **macwiki 路径**：硬编码默认值 `~/.hermes/skills/rainevo/memory/macwiki/`，可通过 `--macwiki` 覆盖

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
