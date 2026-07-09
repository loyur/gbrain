---
name: wiki-content-management
description: Rainevo Wiki content lifecycle — compile pipeline architecture, prompt template management, category reclassification, cross-domain moves, template audit, and macwiki filename conventions (3-tier validation).
domain: rainevo
triggers:
  - wiki reclassify
  - recompile wiki
  - wiki category
  - compile prompt
  - V3 template
  - wiki audit
  - wiki self heal
  - wiki auto repair
  - patrol auto fix
  - wiki self-heal architecture
  - wiki patrol fix
  - system运维 WI
  - filename convention
  - step_filename_heal
  - wiki filename rule
  - FILENAME_RULES
  - wiki naming rule
---

# Wiki Content Management

> 🔗 **wiki 约定中心**：目录结构、命名规则、frontmatter 模板、分类映射的统一权威源见 `references/wiki-conventions-index.md`。修改规则时先更新约定中心，再同步到本 SKILL。

Rainevo's Wiki compilation uses a **two-layer prompt system** — not the `templates/` directory. Understanding this architecture is critical before modifying any wiki component.

## Compile Pipeline Architecture

```
_load_prompt(domain, category)
  → reads prompts/{domain}.md         (domain-level base, e.g. prompts/finance.md)
  + overlays prompts/{domain}/{category}.md  (category-specific, e.g. prompts/finance/个股分析.md)
  → merged prompt sent to LLM via call_with_fallback()
```

### Key Distinction

| Path | Purpose | Used by Code? |
|------|---------|--------------|
| `prompts/{domain}.md` | Domain-level base prompt | ✅ Yes — `_load_prompt()` |
| `prompts/{domain}/{category}.md` | Category-level overlay | ✅ Yes — merged on top of domain |
| `skill://rainevo/wiki_manager/templates/stock_analysis.md` | Human-readable V3 reference | ❌ **Never** — zero Python references | 

**⚠️ Critical: `templates/` is NOT wired into the compile pipeline.** Modifying it has zero effect on actual wiki output. To change output format, modify `prompts/finance/个股分析.md` directly.

## Category Prompt Management

### Creating a New Category Prompt
1. Ensure a compiled directory exists under `{domain}/compiled/{category}/`
2. Create `prompts/{domain}/{category}.md` with format:
   ```
   ## 目录模板：{category}
   - {category-specific rules, 3-6 lines}
   ```
3. Reference existing similar prompts for style (4-line stubs like `prompts/finance/小作文.md` or full V3 like `prompts/finance/个股分析.md`)

### Deleting a Category
1. Delete compiled directory: `rm -rf {domain}/compiled/{category}/`
2. Delete prompt: `rm prompts/{domain}/{category}.md`
3. Reclassify any content into other appropriate categories
4. Remove corresponding raw directory if applicable

### Changing Output Structure (e.g., switch to V3)
1. **Update `prompts/{domain}.md`** — Change hardcoded section requirements to defer to category overlay:
   ```
   - 3. **输出结构以类别覆盖层（下方）指定的格式为准**。如果覆盖层定义了完整章节结构，严格按照覆盖层输出；若无覆盖层或覆盖层未指定输出格式，使用通用结构：
   ```
2. **Update `prompts/{domain}/{category}.md`** — Replace the output format section with the new template structure
3. **Keep 个股分析 V3 template as `skill://rainevo/wiki_manager/templates/stock_analysis.md`** — human reference only 

## macwiki 知识库目录治理

### 法定目录（仅此 3 个，根目录不允许其他顶级目录）

| 目录 | 域 | 内容边界 |
|------|---|---------|
| `ai/` | AI 技术 | 模型架构、Agent 系统、工程工具链、Hermes 基础设施 |
| `finance/` | 金融投资 | 市场知识、个股分析、行业研究、交易经验 |
| `reading/` | 阅读笔记 | 读书笔记、文章评论、产品评测 |

> 根目录允许保留：3 个法定目录 + `.git/` + `.obsidian/`（Obsidian 配置，需 gitignore 动态文件）。
> meta 文件（`hot.md`、`index.md`、`log.md`）由 `update_hot_index.py` 系统维护，**保留**，不手动清除。

### 法定板块枚举（compiled/ 子目录，权威源 = `macwiki/<domain>/index.md`，yaml 必须与 index 严格一致）

新增/删除板块必须先改 index.md，再同步改 yaml 和 compiled/ 目录。index.md 是 compiled 板块的唯一权威源，`config/wiki_classification.yaml` 的 `domain_categories` 必须与 index 完全匹配。

**2026-06-24 实战教训**：白虎审查因 yaml 与 index 分类不一致（finance 缺 2 类、ai 缺 1 类）导致 7 个 wiki_manager 文件被回滚。详见 `references/classification-alignment-gate.md`。

| 域 | compiled 板块（详见 wiki-conventions-index.md §2） |
|----|---------------------------------------------------|
| `ai` | AI技术与模型、Agent与自动化系统、AI工程与工具链、记忆系统、AI产品与应用、AI基础设施、治理安全与评测、Agent运行经验、AI热点与信息、自动进化、工作流程（11） |
| `finance` | AI算力、个股分析、交易规则、周期行业、宏观研究、政策、散户情绪、新能源、方法论、每日信息汇总、每日简报、消费医药、金融地产、高端制造、archive（15） |
| `reading` | 个人成长、人文历史、商业管理、投资理财、科技前沿、跨分类随机、archive（7） |

> `finance/archive` 是归档区（非内容板块）：每日信息汇总 / 散户情绪 超过 15 天保留窗口的 compiled 页面由 `wiki_finance_daily_archive_saturday.sh` 按 `archive/{YYYY年M月}/{来源board}/{原文件名}` 归档于此，永久保留、不再删除。声明为板块仅为通过 self-heal 目录校验，不参与分类路由。

### 板块内容边界（各目录应只包含什么）

各 compiled 目录的内容边界由 `prompts/{domain}/{板块名}.md` 定义。以下是关键目录的判别铁律（2026-06-29 实战确立）：

| 目录 | 应包含 | ❌ 不应包含 |
|------|--------|-----------|
| `散户情绪/` | 每日散户情绪汇总（小红书主站正文/评论、雪球热门动态） | 个股代码、韭研公社个股深度分析、板块事件、zsxq 个股速递、TGV技术分析 |
| `AI算力/` | AI/算力/芯片/半导体/光通信/液冷/华为等概念题材 Wiki | 个股代码（002877 等）、个股深度（韭研公社）、交易流程文档、通用新闻快讯（俄乌、汽油、独岛）、raw 素材、过期市场观点 |
| `个股分析/` | 个股基本面/逻辑/深度分析 compiled 页 | 概念题材列表、每日情绪汇总 |

> **判别原则**：如果 raw_file 的路径（provenance 中）属于 `finance/raw/个股分析/` 或 `finance/raw/archive/`，该 compiled 文件应出现在 `个股分析/` 而非其他目录。如果 raw 来自其他分类（如 `AI算力/`、`知识星球/`），则按 raw 源归属对应的 compiled 目录。

### 个股分析市场子目录编排

`个股分析/` 下可按市场类型建立子目录，分隔不同市场的股票 compiled 页面：

| 子目录 | 市场 | 代码特征 |
|--------|------|---------|
| `港股/` | 香港交易所 | `.HK` 后缀 或 0/8 开头 HK 代码 |
| `北交所/` | 北京证券交易所 | `8xxxxx.BJ` |
| `美股和其他/` | 美股及其他 | 字母开头代码 (NVDA/TSLA) 或非标准命名 |

#### 新增子目录操作步骤

当主公要求新增市场子目录时，三步走：

**① 更新 prompt 目录规则**
修改 `prompts/finance/个股分析.md` 的 `## 目录规则` 行，将新的子目录加入规则描述。prompts/ 在 gitignore 内，无需 commit。

**② 创建目录并移动文件**
```bash
WIKI_DIR="$HOME/.hermes/skills/rainevo/memory/macwiki/finance/个股分析"
mkdir -p "$WIKI_DIR/港股" "$WIKI_DIR/北交所" "$WIKI_DIR/美股和其他"

# 移入港股（.HK 后缀或非标准 HK 代码）
for f in "$WIKI_DIR"/*.HK-*.md; do
  xattr -d com.apple.provenance "$f" 2>/dev/null
  mv "$f" "$WIKI_DIR/港股/"
done

# 移入北交所（.BJ 后缀）
for f in "$WIKI_DIR"/*.md; do
  bn=$(basename "$f")
  [[ "$bn" =~ ^8[0-9]{4}\.BJ- ]] || continue
  xattr -d com.apple.provenance "$f" 2>/dev/null
  mv "$f" "$WIKI_DIR/北交所/"
done

# 移入美股和其他（非标准 A 股格式）
for f in "$WIKI_DIR"/*.md; do
  bn=$(basename "$f")
  [[ "$bn" =~ ^[0-9]{6}\.(SH|SZ|BJ) ]] && continue
  xattr -d com.apple.provenance "$f" 2>/dev/null
  mv "$f" "$WIKI_DIR/美股和其他/"
done
```

**③ 验证文件完整性**
```bash
for d in 港股 北交所 "美股和其他"; do echo "$d: $(ls "$WIKI_DIR/$d" | wc -l)"; done
echo "A股根: $(ls "$WIKI_DIR"/*.md 2>/dev/null | wc -l)"
echo "合计: $(( $(ls "$WIKI_DIR"/*.md 2>/dev/null | wc -l) + $(ls "$WIKI_DIR/港股/" | wc -l) + $(ls "$WIKI_DIR/北交所/" | wc -l) + $(ls "$WIKI_DIR/美股和其他/" | wc -l) ))"
```
合计应等于变更前总文件数，证明无丢失。

#### ⚠️ Pitfall — 港股代码以 8 开头会被误归入北交所
港股股票代码 `83690-美团-WR` 以 `8` 开头。**不能**用 `8*.md` glob 归类北交所，必须先检查 `.BJ` 后缀：
```bash
for f in "$WIKI_DIR"/8*.md; do
  bn=$(basename "$f")
  [[ "$bn" =~ \.BJ- ]] && echo "BSE: $bn" || echo "⚠️ NOT BSE: $bn"
done
```

#### 🔧 市场子目录 prompt 分流（2026-06-24 修复，commit `0b7d656`）
**问题**：`stock_merge.py:1392` 硬编码 `resolved_category = STOCK_MERGE_CATEGORY`（"个股分析"），所有个股都用同一个 prompt。

**修复内容**：
1. `stock_merge.py` — `STOCK_MARKET_SUBDIR_BY_SUFFIX` 加 `"BJ": "北交所"`，改 `"US": "美股"` → `"US": "美股和其他"`
2. `stock_merge.py` — `STOCK_CANONICAL_REL_DIRS` 同步更新
3. `stock_merge.py:1392` — `resolved_category` 改为按 market subdir 分流：有子目录时使用子目录名，A 股保持 "个股分析"
4. `state_index.py:208` — frozenset 更新为 `{"港股", "北交所", "美股和其他", "台湾股"}`
5. 新建 3 个 prompt overlay：`prompts/finance/港股.md`、`prompts/finance/北交所.md`、`prompts/finance/美股和其他.md`

**效果**：港股走 `_load_prompt('finance', '港股')` 加载 `港股.md`，北交所加载 `北交所.md`，美股加载 `美股和其他.md`，A 股保持 `个股分析.md`。

### Git 跟踪边界

**`.gitignore` 排除了所有 wiki 生成物目录**（`ai/`、`finance/`、`reading/`）。这些目录由坚果云同步，**不入 git**。git 只跟踪 `.obsidian/`（部分）和根目录 meta 文件。

对 compiled 页面的删除/修改/归档操作，不要执行 `git add + commit`——坚果云会自动同步。

### 文件名命名规则（2026-07-07 确立）

macwiki 文件名采用 **三层次检验架构**，覆盖 finance/ai/reading 三个域共 35 个目录。全表见 `~/.hermes/skills/rainevo/wiki-content-management/references/wiki-filename-conventions-v3.md`。

#### 设计原则

1. **以中文为准** — canonical 名用中文（概念题材、板块目录），AI 域和 reading 域部分接受英文混合
2. **只告警不改名** — 除「每日信息汇总」外所有目录仅告警不自动 rename。改名风险高（断裂 wikilink、Obsidian 引用、gbrain 索引）。建议先在告警模式运行一段时间确认规则合理
3. **严格/宽松/跳过 三档** — 已知规范目录严格正则检查；概念卡片目录只查非法字符；个股分析父目录跳过
4. **FILENAME_RULES 表式配置** — 新增目录或改格式时只更新 dict，不改代码逻辑

#### 三个层次（详见 wiki-conventions-index.md §3）

| 层次 | 检查内容 | 适用目录 |
|------|---------|---------|
| **严格** | 正则匹配预期格式 | 每日信息汇总、每日简报、散户情绪、自动进化、reading 各目录、个股子目录 |
| **宽松** | 仅检查非法字符、隐藏文件、首尾空格 | AI算力、交易规则、周期行业、宏观研究、政策、新能源、方法论、消费医药、金融地产、高端制造、AI 域全部 11 个目录、reading/archive |
| **跳过** | 不检查 | 个股分析（父目录，子目录单独检查）、ai-computing（KNOWN_LEGACY_DIRS）、index.md/log.md/hot.md/README.md |

#### 全局禁止规则（详见 wiki-conventions-index.md §3.2 — 通用禁令）

所有目录强制：非法字符 `<>:"/\|?*`、隐藏文件（`.` 开头）、首尾空格、扩展名必须 `.md`、保留文件名 `index.md`/`log.md`/`hot.md`/`README.md` 不检查、已知遗留目录 `ai-computing/` 不告警。

#### 严格格式目录一览（详见 wiki-conventions-index.md §3.1）

包括：每日信息汇总、每日简报、散户情绪、自动进化、reading 各目录、个股子目录（港股/北交所/美股和其他）。具体正则和示例见约定中心。

#### 宽松目录（只查非法字符）的设计理由

**finance 概念卡片目录**（AI算力、新能源、消费医药、高端制造、金融地产、周期行业、政策、交易规则）：131/142（92%）文件已是短中文概念名，其余为爬虫导入的长文件名（含日期戳和来源 ID），改名会丢失溯源信息。

**宏观研究/方法论**：文件量小（11/7 个），命名风格已合理，强行规整必要性低。

**AI 域全部 11 个目录**：内容来源多样（手写文档、cron 产物、session 存档、知识卡片），风格差异大（`2026-04-18.md`、`knowledge-ai总览.md`、`conclusion-2026-07-01-auto*.md`、`session-archive-*.md`、`20260612_cron_*.md`），统一格式会破坏大量已有内部引用。

#### 参考

完整命名规则表（含每个目录的命名规则/示例/正则/修正建议）：`~/.hermes/skills/rainevo/wiki-content-management/references/wiki-filename-conventions-v3.md`

### 非法目录清理工作流

1. **扫描**：`ls -la` 确认根目录实际内容
2. **统计**：`find <dir> -type f | wc -l` + `du -sh` 摸底规模
3. **提取归类**：逐一判断文件价值
   - 有架构决策/重要经验 → 编译后移入法定目录（修正 frontmatter tags/type/domain）
   - 纯 changelog/测试/重复修复记录 → 直接删除
4. **移动**：`cp` + `git rm`（不用 `git mv`）
5. **删除原目录** + 清理缓存（`.state/`、`.quarantine/`、`.DS_Store`、嵌套 `.git/`）
6. **git add + commit**（拆 commit 如果变动大）
7. **验证**：根目录只剩 3 个法定目录 + `.git/` + `.obsidian/` + `.DS_Store`

### rainevo/ 自动结论文件特征

`rainevo/*.md`（conclusion 文件）的 frontmatter 中：
- `routing_tags.domain` = `infra`
- `routing_tags.route` = `skip`
- `routing_tags.route_reason` = `low_fitness`
- 绝大多数 topic 为 `["rainevo", "auto_crystallize"]`
- 内容格式：`review_gate pass / tier=low / commit=pending`

**判断标准**：只保留包含明确架构决策或可复用运维经验的（极少数），其余全部删除。不要逐个读取全文——看 frontmatter 的 topic 和 metadata_json 即可过滤 95%。

### hermes-session 会话捕获文件由 Rainevo Memory Provider 写入，不由手动入库。对于用户投递的**群聊每日总结（段子群每日总结）**，有独立手动工作流：

### 外部文章（公众号/网页）入库工作流

当用户投递公众号文章/网页链接（如炒股群围观记录、深度研报、新闻解读），按以下步骤入库：

**步骤：**

1. **提取内容** — 用 `web_extract` 获取文章全文 Markdown
2. **保存原始资料到 macraw** — 写入 `macraw/finance/群围观记录/<标题>_YYYY-MM-DD.md` 或同类 raw 目录
   - 记录原始 URL 在正文开头或 frontmatter
3. **编译到每日信息汇总** — 追加摘要到已有 `finance/每日信息汇总/YYYY-MM-DD.md`（在 `AUTO-GENERATED:WIKI-MANAGER END` 之后），以新章节插入
4. **编译到概念题材 wiki** — 提取文章涉及的核心主线，更新/创建对应概念页面（必须属于 index 允许的分类）：
   - 已有概念页 → 追加「YYYY-MM-DD 来源名」小节，2-3 句关联观点
   - 无对应页且主线明确 → 新建简明概念页（必须带 `type: concept` frontmatter，分类属于 index）
5. **核心个股（可选）** — 仅对文章的"情绪锚点"类核心股票，追加信息到已有个股分析页面（不新建不存在的个股页）

**关键规则：**

| 用途 | 正确做法 |
|------|---------|
| RAW 源 | `macraw/finance/群围观记录/<标题>_YYYY-MM-DD.md` |
| 每日信息汇总 | 追加新章节到已有 `finance/每日信息汇总/YYYY-MM-DD.md` |
| 概念页 | 追加到已有概念页，或新建（必须 `type: concept`，分类属于 index） |
| 个股页 | 只追加到已有页面，不新建 |

**⚠️ Pitfall：delegate_task 子代理可能写入错误 vault 路径**

用 `delegate_task` 派工编译时，子代理的工作目录可能解析到 `~/macwiki/`（用户 home 下的同名目录）而非正确的 `~/.hermes/skills/rainevo/memory/macwiki/`。表现为：主系统找不到新文件，但子代理声称写入成功。

- **诊断**：`find ~/macwiki -name "<预期文件名>"` 命中 → 写错路径了
- **修复**：`cp` 到正确路径，清理错误位置
- **预防**：
  - 在 `delegate_task` context 中**显式写全绝对路径** `~/.hermes/skills/rainevo/memory/macwiki/finance/...`
  - 或改用玄武 profile 执行（`hermes --profile xuanwu chat -q "..."`），cwd 和工具集对齐主 vault
  - **子代理完成后必须验证输出路径**（`find` + `ls` 确认文件存在且路径正确）

**详细参考：** `references/external-article-ingestion.md`（2026-06-24 实战案例：25个炒股群围观记录入库）。

### 群聊总结（段子群每日总结）入库工作流

当用户投递「段子群每日总结」DOCX（早间群聊市场总结，昨15点至今8点），按以下步骤入库：

**步骤：**

1. **提取文本** — 用 `python-docx` 从 DOCX 提取全文
2. **保存原始资料到 macraw** — 创建 brain 页面 `macraw/段子群每日总结_YYYY-MM-DD`
   - type: `source-summary`, domain: `finance`, status: `raw`, category: `raw`
   - tags: `[daily-brief, duanzi-group, finance, raw]`
   - provenance 记录原始 docx 路径
3. **追加到每日信息汇总** — **不新建 wiki 页面**。将摘要追加到已有 `finance/每日信息汇总/YYYY-MM-DD.md`（在 `AUTO-GENERATED:WIKI-MANAGER END` 之后）
4. **个股/行业信息（可选）** — 仅当主公明确要求时才做：
   - 个股 → 更新已有 `finance/个股分析/<code>-<name>.md`
   - 行业 → 更新已有 `finance/AI算力/<topic>.md` 等
   - **不新建不存在的页面**

**关键规则（主公 2026-06-24 纠正）：**

| 用途 | 正确 | ~~错误（已弃用）~~ |
|------|------|-------------------|
| RAW 源 | `macraw/段子群每日总结_YYYY-MM-DD` | ~~`macclaw/finance/raw/finance/...`~~ |
| 编译内容 | 追加到 `finance/每日信息汇总/YYYY-MM-DD.md` | ~~新 wiki 页、新行业页~~ |
| 目录索引 | 参照 `finance/index` 已有板块划分 | ~~不新增目录~~ |

**详细参考：** `skill://rainevo/wiki_manager/references/duanzi-group-compilation.md`（含 pitfall 和 CJK 路径兼容问题）。 

**落盘位置**：`ai/raw/hermes-session/<date>/<turn>.md`（slug 前缀由 `plugins/rainevo/__init__.py` 的 `_session_slug` 定义）。会话流水作为 ai 域的原始素材，会被 `wiki_compile` 扫描编译进 `ai/compiled/` 对应板块。

**判断标准**：默认全部保留（会自动编译提炼）。若需手动清理，先确认对应 DB slug（`gbrain list --type hermes-session`）同步处理，避免 DB 与文件系统不一致。

## 概念题材 Wiki 创建工作流

当主公要求"根据 tushare 概念题材创建概念 Wiki"时，按以下流程操作。

### 铁律

**概念题材页面不得新建独立目录。** 必须按主题归入已有 finance compiled 目录中。这是主公 2026-06-24 明确纠正的——不要创建 `概念题材/` 目录，应把每个概念页放入最匹配的现有目录。

### 标准映射

| 概念分类 | 目标目录 |
|---------|---------|
| AI/芯片/算力/光通信/华为/6G/5G/云计算/存储 | `AI算力/` |
| 光伏/电池/储能/风电/核电/氢/新能源汽车/充电桩/无人驾驶 | `新能源/` |
| 医药/CRO/消费/白酒/食品/电商/家电/旅游/传媒/游戏 | `消费医药/` |
| 机器人/军工/航天/航空/无人机/机器视觉/传感器 | `高端制造/` |
| 金融/支付/数字资产/地产/物业 | `金融地产/` |
| 金属/化工/航运/物流/有色/自贸区/一带一路 | `周期行业/` |
| 国企改革/碳中和/乡村振兴/农业/水利/环保/专精特新 | `政策/` |
| 融资融券/沪深股通/ST/高股息/并购重组 | `交易规则/` |

### 实施步骤

```bash
# 1. 从 tushare 获取概念列表
ts.set_token(TUSHARE_TOKEN)
pro = ts.pro_api()
df = pro.ths_index(type='N')  # N=概念, I=行业
# 过滤掉指数型概念 (8833xx) 和季度预增类

# 2. 按映射表分类，逐概念创建 .md 文件到对应目录
# 每个概念页 frontmatter:
# ---
# title: {概念名}
# type: concept
# domain: finance
# category: {目标目录}
# concept_code: {tushare 代码}
# stock_count: {成分股数}
# ---

# 3. 验证分布
for d in AI算力 新能源 消费医药 高端制造 金融地产 周期行业 政策 交易规则; do
  grep -rl "^type: concept" "$MACWIKI/$d/" 2>/dev/null | wc -l
done
# 总计 = tushare 概念总数（过滤后），无文件丢失
```

### 后续 enrich

- 重要概念（人形机器人、DeepSeek、低空经济等）可补充 tushare 成分股数据到 `related_stocks` 字段
- 后续 macraw 有对应 raw 源文档时，编译管线会自动识别主题并更新概念页（通过已存在的 frontmatter `type: concept` + `category` 匹配）
- 概念页 prompt overlay 位于 `prompts/finance/概念题材.md`（虽然目录不存在，prompt 保留供后续 LLM 编译使用）

### Pitfall

- **DRG/DIP 含 `/`** → 文件名需替换为 `_`，否则报 FileNotFoundError
- **港股代码以 8 开头**（如 83690-美团-WR）→ 不可简单用 `8*.md` glob 归类北交所，需检查 `.BJ` 后缀
- **不要跳过"低辐射玻璃"等边缘概念**——用映射表兜底，确保每个概念都有归宿
- **概念数量很大**（同花顺 407 个），分批创建，先用基本信息填充，再逐步 enrich
- **frontmatter 必须带 `type: concept`**，这是后续管线识别概念页的唯一标记

## Content Reclassification

When moving files between domains/categories:

1. **Identify** all files in source category(ies)
2. **Map** each file to target category based on content topic
3. **Copy** files to target directory (do NOT use `git mv` — `cp` + `git rm` is more reliable)
4. **Handle conflicts**: If target file already exists, compare content and keep the newer/more complete one
5. **Clean up**: Delete source directory, remove prompt, update raw references
6. **Verify**: Check destination directory file counts add up

### Cross-Domain Move Pattern (e.g., finance → AI)
```
cp {src} ~/.hermes/skills/rainevo/memory/macwiki/ai/{target}/
delete_prompt("finance/{category}")
git rm -r finance/compiled/{category}/
git add ai/compiled/{category}/*
```

## Template Audit

To audit whether all compiled directories have matching prompts:

```bash
# List all compiled directories
ls -1d {domain}/compiled/*/

# List all prompts
ls -1 prompts/{domain}/*.md

# Find gaps (directories without prompts)
comm -23 <(ls -1d {domain}/compiled/*/ | sed 's/.*\///' | sort) <(ls -1 prompts/{domain}/*.md | sed 's/.*\///' | sed 's/\.md$//' | sort)
```

- `references/daily-info-template-drift-2026-06-15.md` — 06-07 → 06-15 模板漂移案例研究（系统化 prompt drift 的实测样本：硬编码 `SYSTEM_PROMPT` + ``` code fence 包裹 + `PRESERVED_APPEND_HEADINGS` 跨编译污染，含结构 gate 脚本与回归预防清单）— **已于 commit `217577c` 落地**
- `references/daily-info-deepseek-audit-2026-06-15.md` — LLM 编译后 DeepSeek 兜底审查模式（主公指示"每次编译都让 DeepSeek 兜底审查一次"；方案选项 D：审查失败阻塞 deliver、本地文件保留；commit `a4f6219` 落地；含 4 个新单元测试 + 三窗口 dry-run 验证）
- 个股分析 V3 Template Structure

The canonical stock output format (as defined in `prompts/finance/个股分析.md`):

```
# {股票名称}（{股票代码}）Wiki
## 一、这家公司靠什么赚钱？
### 核心业务（当前）
### 业务定位
## 二、现在赚得怎么样？
### 已确认财务数据
### 业绩解读
## 三、未来增长点在哪？确定性如何？
### 🔥 增长点 N / 已确认事件 / 弹性预测 / 确定性评级
## 四、有什么风险？严重程度？
### 🔴🟡🟢 风险分级 + 缓释措施
## 五、现在值得关注吗？为什么？
### 核心矛盾 / 支持理由 / 警惕点 / 一句话总结
## 附录：关键验证点
### 来源锚点 / 冲突与待核实 / 板块归类
```

## Incremental Compile Router (Cron)

The cron system runs `skills/rainevo/scripts/wiki_compile_router.py`（cron 走 `rainevo compile route` CLI） on fixed windows (01:20, 05:20, 09:20, 13:20, 17:20, 21:20) plus a full-route at 22:20. The router scans raw files, classifies by difficulty (top 10% → 玄武 DeepSeek "high" tier, rest → Xunfei parallel tier), then runs bounded `wiki_manager compile` subprocesses.

### wiki_manager compile Return Codes

| Code | Meaning | Cron Impact |
|------|---------|-------------|
| 0 | All success | ✅ No issue |
| 1 | **Quality/size gate SOFT failure** — compilation completed but quality score too low or output oversized | ✅ Non-fatal (fixed 2026-06-13) |
- `references/daily-info-model-routing-2026-06-15.md` — daily_info_compile 模型路由架构文档（2 档路由 vs 主公期望的 3 档：简单→讯飞 / 中等→glm-5-turbo / 困难→deepseek）

### Router Spawns Multiple Subprocesses

Each router run creates **parallel + high tier** child processes:
- `wiki-route-parallel-finance-raw` → `compile --max-jobs 6 --workers 1` (bulk raws, 1-2h)
- `wiki-route-parallel-finance-note-industry` → `compile --max-jobs 1 --workers 1` (note-industry, ~1h)
- `wiki-route-high-finance-note-investment` → `compile --max-jobs 1 --workers 1 --inter-file-delay 2.0` (harder items)
- Plus scan-phase plans for each sub-category

Plan files accumulate in `state/compile_plans/` (hundreds of KB each, 4-hour intervals). These are normal — the router uses `--resume <run-id>` to pick up where it left off.

### Multi-Target Compile (2026-07-07+)

**Problem**: Current pipeline is 1:1 (one raw → one compiled target). But a raw may contain info relevant to a stock wiki AND a concept wiki simultaneously.

**Architecture design**: `~/.hermes/plans/multi-target-compile-architecture.md`

**Approach (Route A — 3-stage LLM-driven with quality gate)**:
0. **Quality gate**: `_quality_score(body, fm)` scores content on 4 dimensions before any LLM call.
   - low / medium → returns empty list, caller falls through to single-target path
   - high → proceeds to LLM entity recognition
1. **Entity extraction**: 1× LLM call per raw, outputs up to 5 entity targets (stock/concept/sector/policy)
2. **Dispatch + dedup**: Check idempotency table (`content_hash` + `target_path`), filter compiled targets
3. **Per-target compile**: For each target, run independent read→analyze→merge→write (reuse existing compile core)

**Quality gate scoring** (implemented in `multi_target.py:_quality_score()`):
- **4 dimensions**: info density (max 4.0), stock association (max 3.0), concept coverage (max 2.0), timeliness/density (max 1.0)
- **Grading**: normalized ≥0.30 → **high** (proceed to LLM entity recognition → multi-target compile), ≥0.12 → **medium** (return [], caller falls back to single-target compile via 青龙), <0.12 → **low** (return [], caller falls back to mechanical append via 白虎)
- **路由原则**：quality gate 的 low/medium 不是"降级"而是"重新路由"。入口判出 medium 后退出多目标路径，回到原单目标编译（青龙）。不继续在 multi_target.py 内兜着。详见 `hermes-routing-brain` SKILL.md §按路由分类，中等让青龙执行。
- **Tracked entities**: 22 portfolio/priority stocks in `_TRACKED_ENTITIES` set
- **Concept keywords**: ~70 sector/concept/policy keywords in `_QUALITY_CONCEPT_KEYWORDS` set
- **Threshold calibration**: tuned against real content from daily compile pipeline — flash news→low, thematic-only→medium, stock code+financial terms+tracked entity→high
- Full scoring details in `references/multi-target-quality-gate.md`

**Status**: Multi-target compile implemented (default `multi_target_enabled=False`, shadow mode). Quality gate integrated at `resolve_multi_targets()` public entry. Pending user activation.

### ⚡ Manual Compile Throughput Tuning

When running a manual batch compile (not via cron router), the default `--max-jobs 6 --workers 1` processes only ~6 pages per run. For bulk operations (e.g., recompiling 400+ AI pages), increase parallelism:

```bash
# Fast mode — 3 workers, up to 100 jobs (~3-5 min per 100 pages)
python -m skills.rainevo.wiki_manager compile --domain ai --resume <plan-id> \
  --max-jobs 100 --workers 3 --inter-file-delay 0.5
```

**Worker count vs throughput:**
- 1 worker × 6 jobs: ~6 pages/run (cron-safe default, ~10-15 min per 100 pages)
- 3 workers × 100 jobs: ~3-5 min per 100 pages (manual only — may hit provider rate limits)
- Increase `--inter-file-delay` when receiving 429 rate-limit errors

**2026-07-04 实测:** AI domain 435 pages with default batch = 73 runs needed; with 3×100 batch = ~5 runs. Use manual mode for ad-hoc recompiles; keep cron at 1×6 for background stability.

### Debugging Failed Wiki Compile Cron Jobs

1. **The `no_agent` log is often empty** — the cron wrapper redirects output to `logs/wiki_compile_router_cron.log` via `>>` append. Check there for the JSON output with per-domain `returncode`, `stdout_tail`, `stderr_tail`.
2. **Read the tail of `wiki_compile_router_cron.log`** — look for `"ok": false` and scan the `results` array for `returncode != 0` entries.
3. **`returncode=1` in results** = quality/size gate issues (non-fatal after fix); check `stderr_tail` for warnings like `quality check failed score=33`.
4. **`returncode=124`** = timeout; reduce `--max-jobs` or `--workers` for the affected tier.
5. **All windows share the same command** — the cron wrapper scripts are identical across time windows; a failure in one window is not window-specific.

### review_gate.sh False Positives

When intentionally changing behavior (e.g., relaxing exit code checks), the automated reviewer (Codex/白虎) may flag it as "behavior regression" — it lacks business context about return code semantics. This is a known false positive pattern; document the rationale in the commit message and proceed if the change is verified correct.

## Compiled 页面过期审计工作流

当需要对 compiled 页面做批量清理/归档时，按以下流程：

### 分类标准

| 类型 | 判断 | 处理 |
|------|------|------|
| 日资讯/盘前资讯（每日信息汇总 split 产物） | 超过 14 天 → 时效已过 | **删除**（个股数据已通过 canonical_stock 页面保留） |
| 年份研究报告（如 2024商业航天） | 基础行业数据仍有结构参考价值 | **归档**（`status: archived` + `archive_reason`） |
| Draft insight 页面（群聊总结拆解） | 含未证实传言 / gap 警告 / 缺乏验证指标 | **归档**（同上，注明具体缺陷） |

### 操作步骤

1. `find finance/compiled/ -name "*.md" | grep -E "目标关键词"` 定位文件
2. `head -60` 读 frontmatter（status、created、updated、source、confidence）
3. 批量删除：`rm -f`（日资讯类）
4. 批量归档：`patch` frontmatter `status: "archived"` + `archive_reason: "具体原因"`
5. 验证：遍历检查 status 是否正确更新/文件是否删除

### ◇ 按 frontmatter 审计异常分类（2026-06-29 实战）

当怀疑某个 compiled 目录混入了错误分类的文件（如个股分析进了散户情绪），不要逐个读全文——效率太低。按以下步骤审计：

1. **扫描 frontmatter**：遍历目录下所有 .md 文件，提取 `category` 字段：
   ```bash
   for f in "$MACWIKI/finance/散户情绪/"*.md; do
     bn=$(basename "$f")
     category=$(grep -m1 '^category:' "$f" | sed 's/category: "//;s/"//')
     title=$(grep -m1 '^title:' "$f" | sed 's/title: "//;s/"//')
     raw=$(grep -m1 'raw_file' "$f" | grep -oP '(?<=raw_file": ")[^"]+')
     echo "$bn | category=$category | raw=$raw | title=$title"
   done
   ```

2. **判断规则**：
   - `category` 与所在目录名不一致 → 编译时管线路由错了，需移动
   - `raw_file` 路径指向其他分类的 raw 目录（如 `个股分析/` 的 raw 进了 `散户情绪/` compiled）→ 编译路由异常
   - 个股代码文件名（纯数字如 `002877.md`）在非个股分析目录 → 应归个股分析
   - `provenance` 显示 `final_compile="llm"` + `raw_file` 指向个股分析路径 → 需移

3. **raw 源完整性确认**：在删除/移动前，确认 raw 源文件存在于 macraw 对应路径：
   ```bash
   MACRAW="$HOME/.hermes/skills/rainevo/memory/macraw"
   for raw_path in $(grep -h 'raw_file' "$MACWIKI/finance/散户情绪/"*.md | grep -oP '(?<=raw_file": ")[^"]+'); do
     [ -f "$MACRAW/$raw_path" ] && echo "✅ $raw_path" || echo "❌ MISSING: $raw_path"
   done
   ```

4. **批量操作**：确认全部 raw 存在后，删除 compiled 文件 → 清理 compiled manifest → 触发全量 compile

## _resolve_category 路由优先链（关键架构知识）

`_resolve_category()`（`normalizers.py:1098`）是编译管线将 raw 文件映射到 compiled 分类的核心函数。它的优先链如下，**前序命中会短路后续步骤**：

```
1. CLI --category 参数                    → 直接归一化返回
2. frontmatter category 字段             → 归一化后返回（或 pending）
3. _finance_raw_parent_category():        ← 此步读取 source_category_map
   a) source_special 检查（如 stock tokens）
   b) source_category_map 显式映射        ← ⚡ 强映射，命中即返回
   c) config.categories 直接命中         ← 目录名恰好是合法 category
   d) category_aliases 别名解析
4. concept_candidate（正文概念关键词匹配）  ← 概念弱匹配
5. infer_category (keyword rules)         ← 基于正文关键词的兜底分类
6. FINANCE_PENDING_CATEGORY ("__pending__") ← 不落盘、不报错
```

### ⚠️ source_category_map 是强映射，绕过 infer_category

这是最常被误解的点。当 `_finance_raw_parent_category()` 在 `source_category_map` 中命中一个 raw 父目录名时，返回的 category 在 `_resolve_category()` 后续流程中有特殊处理（`normalizers.py:1154-1177`）：

```python
parent_category = _finance_raw_parent_category(...)  # 从 source_category_map 命中
if parent_category:
    if parent_category in FINANCE_PATH_STRICT_CATEGORIES:  # {"交易规则","系统运维"}
        return parent_category                            # → 直接返回，无进一步路由
    parent_is_concept_category = bool(finance_subcategories().get(parent_category))
    if parent_subcategory or not parent_is_concept_category:
        return parent_category  # ← 非概念板块（如 每日信息汇总）直接返回，跳过 infer_category
```

**关键行为**：当 `parent_category` 不是概念板块（没有 `concept_wikis` 子分类）时，`_resolve_category()` **立即返回**，不会调用 `infer_category()` 做基于内容的关键词匹配。这意味着：
- **raw 文件被 source_category_map 命中后，其内容完全不参与分类决策**
- 正文中的个股代码、行业关键词等完全被忽略
- 这与其他分类字段（frontmatter、concept_candidate、infer_category）不同——那些在特定条件下可以被后续步骤覆盖

**诊断方式** — 判断一个 raw 目录是否正在被强映射劫持：
```python
from skills.rainevo.wiki_manager.classification import get_classification_rules
rules = get_classification_rules()
mapped = rules.finance_source_category_map()
print(mapped)  # 显示所有 source_category_map 条目
# 如果目标 raw 目录名在此字典中 → 所有该目录的文件被强映射
```

### 修复模式：让特定来源走 LLM 内容分类而非硬路由

当需要让某类来源（如知识星球）的 raw 文件按实际内容分类（个股分析→个股分析/，宏观研究→宏观研究/，而非全部塞到每日信息汇总），需同时修改两处：

| 层面 | 操作 | 文件 |
|------|------|------|
| **编译侧**（分类决策） | 从 `source_category_map` 移除该来源的硬映射 | `config/wiki_classification.yaml` |
| **采集侧**（raw 写入路径） | 确保 raw 文件不被写入其他有映射的目录 | `skills/rainevo/scripts/postcrawl_refine.py` |

**两处必须同时检查**。只改编译侧的话，如果 raw 文件已经在一个有映射的目录下（如 `每日信息汇总/`，因 `每日信息汇总: "每日信息汇总"` 映射存在），仍会被强映射回该分类。

**验证方法**：对目标 raw 文件手动计算分类，确认 `_resolve_category` 走到 `infer_category` 分支：
```python
# 在 wiki_manager 目录下运行
from pathlib import Path
from skills.rainevo.wiki_manager.normalizers import _resolve_category, _finance_raw_parent_category
from skills.rainevo.wiki_manager.compiler import DomainConfig
raw_path = Path("macraw/finance/raw/知识星球/sample.md")
raw_root = Path("macraw/finance/raw")
title = "..."  # 从 frontmatter 读取
body = "..."   # 从正文读取
parent = _finance_raw_parent_category(raw_path, raw_root, title, body, config)
print(f"parent_category={parent}")  # 应为 ""（如果映射已被移除）
if not parent:
    print("→ 走 infer_category 分支（基于内容分类）✅")
else:
    print(f"→ 被强映射到 {parent}（source_category_map 仍命中）⚠️")
```

### ◇ 每日信息汇总目录污染审计（2026-07-05 实战：172 文件，92.4% 违规）

`每日信息汇总/` 目录被 wiki_manager 管道错误 dump 了 159 个 raw 源文件（知识星球/韭研公社/发现报告等）。这些文件的 frontmatter `category` 已正确标记为 `散户情绪`/其他分类，但物理目录仍在 `每日信息汇总/`。这是**管道路由缺陷**——编译后文件未按 raw 的 category 路由到正确目录。

**快速诊断：**
```bash
cd "$MACWIKI/finance/每日信息汇总"
for f in *.md; do
  cat=$(head -5 "$f" | grep 'category:' | sed 's/.*category:\s*//' | sed 's/"//g')
  echo "$f | category=$cat"
done | grep -v 'category=每日信息汇总' | wc -l
# 输出>0 → 目录被污染
```

**文件分型映射（2026-07-05 实战）：**

| 类型 | 文件名特征 | 建议路由 |
|------|-----------|---------|
| 个股分析/推荐 | 含股票名+代码+「建议关注」等 | `个股分析/` |
| 券商研报 | 含券商名（中信/华泰/招商） | `个股分析/` |
| 发现报告 | 前缀 `发现报告(XXX证券)-` | `个股分析/` 或 `宏观研究/` |
| 散户情绪 | frontmatter `category: 散户情绪` | `散户情绪/` |
| 新闻快讯 | 单条新闻 | `散户情绪/` 或 `每日简报/` |

**详细操作步骤、根因分析和预防措施：** 见 `references/daily-info-directory-contamination-audit.md`。

macwiki 知识库 `.gitignore` 排除了 `finance/`（以及 `ai/`、`reading/`、`rainevo/`），由坚果云同步。**不要对 finance/ compiled 页面执行 `git add + commit`**——git 会拒绝。变更通过坚果云实时生效。

仅 `.obsidian/` 配置、`note/` 和根目录 `meta` 文件入 git。

## Wiki 四条核心铁律

> 四条铁律详见 wiki-conventions-index.md §1。以下为在本 SKILL 中的具体体现位置：
> - 铁律①（macraw=源文档，macwiki=人机共读）：自愈只扫描 macwiki；巡查发现 macraw 问题→仅告警不修复
> - 铁律②（先读再编译，不机械添加）：任何写入前先 `read_text()`/`get_page()` 读原文
> - 铁律③（不覆盖，必须编译融合）：每文件只写一次；多个修复合并为一次写入
> - 铁律④（最后编译必须经过 LLM 分析）：自愈脚本只做确定性修复（目录合规/分类对齐/命名检查/污染过滤），内容级修正交给 LLM 编译管线；任何 compiled 产物的写回前不做机械拼凑

---

## Wiki 自愈 Cron（v3 方案，取代旧巡检）

**当前状态**（2026-07-07 落地）：

| 时间 | cron id | 做什么 | 方式 |
|------|---------|--------|------|
| **09:00** | `macwiki-self-heal-morning` | 全量自愈（目录→分类→命名→信息汇总） | no_agent 直跑 |
| **21:00** | `macwiki-self-heal-evening` | 当日增量自愈 | no_agent 直跑 |

> ⏱ **时间线 + 各 step 详细说明见 wiki-conventions-index.md §7**。以下只记录本 SKILL 特有的架构信息。

**核心脚本**：`~/.hermes/scripts/cron/wiki_self_heal.py`

**4 步顺序执行**（非多组件流水线，具体见约定中心 §7.1-7.4）：
1. **目录合规**
2. **分类对齐**
3. **文件名合规**（只告警不改名，规则见 `~/.hermes/skills/rainevo/wiki-content-management/references/wiki-filename-conventions-v3.md`）
4. **每日信息汇总污染修复**

**exit code 策略**：0=全合规静默，2=致命故障推飞书。

**设计原则**：
- 不用 agent dispatch（`hermes --profile xuanwu chat`），改为 no_agent Python 脚本 -> 确定性修复、<60 秒、免 token 开销
- 不搞复杂 pipeline（弃用 v2 的 issue_grouper/file_reader/proposal_generator/file_merger/wiki_writer 六件套），改为 1 个脚本 4 步
- 体现 4 条铁律：仅扫描 macwiki（铁律①）、每类修复前 `read_text()`（铁律②）、每文件只写一次（铁律③）、自愈不做内容级修正交给 LLM 管线（铁律④）

**历史教训**（适用旧巡检，已停止）：
- `wiki-health-patrol`（06:30 只读巡检）**已于 2026-07-07 移除**（主公要求每天只跑 09:00/21:00 两次自愈，不需要 3 次）
- v1/v2 的只读巡检方案已被 v3 自愈方案完全取代。旧巡检器脚本保留但不再被 cron 调用。

### 脚本与触发

- **核心脚本**：`~/.hermes/scripts/cron/wiki_self_heal.py`
- **cron wrapper (morning)**：`~/.hermes/scripts/cron/no_agent/wiki-self-heal-morning.sh`（`--mode=full`）
- **cron wrapper (evening)**：`~/.hermes/scripts/cron/no_agent/wiki-self-heal-evening.sh`（`--mode=incremental`）
- **设计文档**：`~/.hermes/plans/wiki-cron-self-heal-v3.md`
- **手跑**：`cd ~/.hermes && python3 scripts/cron/wiki_self_heal.py --mode=full`

### 7 条规则（+ 1 info）

| 规则 | severity | 内容 | 复用 |
|------|---------|------|------|
| R1 根目录法定域 | high | macwiki 根目录只允许 ai/finance/reading（代码三元组） | 新写 |
| R2 classification-alignment | high | index.md 编译板块 == yaml `domain_categories`（逐域） | 新写（落地 alignment-gate.md 思路） |
| R3 category 与目录名一致 | warning | compiled 文件 frontmatter `category` == 所在目录名 | linter.lint_domain（补 reading） |
| R4 raw 源完整性 | warning | compiled 引用的 raw 源文件存在（canonical_stock 范围） | wiki_consistency_check |
| R5 macraw raw 野目录 | high | macraw/<domain>/raw 下不应有未映射的野目录（合法集 = domain_categories ∪ source_category_map.keys） | 新写 |
| R6 canonical_stock section | warning | canonical_stock 页含 `## 摘要` + `## 来源/资料来源` | wiki_compiled_quality_audit |
| R7 prompts 覆盖 | warning | 每个 compiled 板块有对应 prompt 模板 | prompt_template_audit |
| R8 manifest 新鲜度 | info | `finance_compiled_manifest.json` age（>7d 提示，非门禁） | 新写 |

> **note 域债务已清理（2026-06-30）**：此前 SKILL 历史把 note 列为第 4 法定域，已从法定目录和板块枚举中移除。巡检以代码三元组为准。`note/` 如仍存在于磁盘，按「非法目录清理工作流」处理。

### 处置策略（主公 2026-06-29 选定）

**只告警报告，不自动改文件。** 巡检器只读，不 mv/rm/写任何 vault 文件，只写报告到 `logs/wiki_health/`。

| 情况 | 巡检 exit | wrapper exit | 是否推飞书 |
|------|----------|-------------|-----------|
| 全合规 | 0 | 0 | 静默 |
| 仅 warning/info 异常（历史存量） | 1 | **0** | 静默（报告落盘） |
| 有 high 异常（结构性问题） | 1 | **1** | ✅ 推飞书 |
| 巡检自身致命故障 | 2 | 透传非0 | ✅ 推飞书（真故障） |

**为什么 warning 静默**：wiki 历史存量有数千条 warning（如旧概念页 frontmatter `category=概念题材` 与目录名 `AI算力` 不一致），逐次推飞书会刷屏。warning 只落盘供人工或派玄武批量处理。high 才是必须立即知晓的结构性问题（根目录野目录、yaml↔index 漂移、macraw 全新野目录）。

### 报告位置

- `logs/wiki_health/wiki_health_YYYY-MM-DD.json`（结构化）
- `logs/wiki_health/wiki_health_YYYY-MM-DD.md`（可读）
- cron 运行日志：`logs/cron/no_agent/wiki-health-patrol_<stamp>.log`

### 异常处置流程

收到 high 飞书告警后：
1. 读 `logs/wiki_health/wiki_health_<date>.md` 的对应规则节，确认是哪条 high
2. **R1（根目录野目录）**：按「非法目录清理工作流」处理，注意 macraw 巨型活跃野目录（知识星球/其他新闻）靠 `source_category_map` 映射，不物理移动（commit `3bf1f5e0` 策略）
3. **R2（yaml↔index 漂移）**：按 `references/classification-alignment-gate.md` 对齐，先改 index.md 再同步 yaml，不创建新目录
4. **R5（macraw 全新野目录）**：检查采集器 `route_category` 是否又产出非法 category（commit `8775795b` 曾修过同类）
5. 修复后手跑巡检验证：`python -m skills.rainevo.wiki_manager.wiki_health_patrol --json`，确认该规则 `passed=true`

> **不阻塞编译**：巡检独立于 `wiki_compile_router`，只读不争资源，不阻塞任何编译 cron。

## 检测→修复→验证闭环（自愈架构 v3）

**当前自愈方案为 v3（极简版）**：1 脚本 4 步顺序执行（非 6 组件流水线），no_agent 直跑。详见 `~/.hermes/plans/wiki-cron-self-heal-v3.md`。

| 对比 | v2（已弃用） | v3（当前运行） |
|------|------------|--------------|
| 架构 | 6 组件流水线（issue_grouper/file_reader/proposal_generator/file_merger/wiki_writer/repair_*） | **1 脚本 4 步顺序执行** |
| 运行方式 | scheduler→agent dispatch | **no_agent Python 直跑** |
| 修复粒度 | 按问题类型拆多个模块 | **按文件一次性融合** |
| cron 数量 | 3 条（06:30/09:00/21:00） | **2 条（09:00/21:00）** |
| 设计文档 | `references/wiki-patrol-self-heal-plan.md` | `~/.hermes/plans/wiki-cron-self-heal-v3.md` |

### 完整方案

- **v3 方案**（当前运行）：`~/.hermes/plans/wiki-cron-self-heal-v3.md`（极简版，1 脚本 4 步顺序执行，no_agent 直跑）
- **v2 方案**（已弃用，6 组件流水线）：`~/.hermes/plans/wiki-patrol-self-heal-v2.md`
- **v1 方案**（已弃用，原始流水线）：`~/.hermes/plans/wiki-patrol-self-heal-plan.md`

2026-07-07 研究确定：现状"只告警不修复"策略导致问题积累超 4500 条（R4 raw 缺失 4537、R5 野目录 8 个、每日信息汇总体积超标 248KB/14 Manual Notes）。需要闭环自愈架构。

### 架构图

```
                    巡检触发（06:30 / 09:00 / 21:00）
                            │
                            ▼
               Phase 1: 检测（复用 wiki_health_patrol.py R1-R8）
                            │
                            ▼
               Phase 2: 修复策略决策
               ┌──────────┐ ┌──────────┐ ┌──────────┐
               │ 自动修复  │ │ 半自动   │ │ 仅告警   │
               │ (低风险)  │→│ (需确认)  │ │ (需人工)  │
               └─────┬────┘ └────┬─────┘ └────┬─────┘
                     │            │              │
                     ▼            ▼              ▼
               执行修复 / 生成patch / 推飞书
                            │
                            ▼
               Phase 3: 验证（rerun 相关检测规则）
                            │
                            ▼
               Phase 4: 报告与通知
```

### 修复规则分级

| 级别 | 行为 | 适用场景 | 每日上限 |
|------|------|---------|---------|
| 🟢 自动修复 | 直接执行，写变更日志 | frontmatter 补全、category 修正（同目录内）、每日信息汇总 forbidden 过滤、macraw 野目录标记 | 无限制 |
| 🟡 半自动 | 生成 patch 供确认 | yaml↔index 对齐、跨目录移动、目录创建/删除 | ≤30 文件/次 |
| 🔴 仅告警 | 推飞书 + 写入日志 | 根目录野目录/文件、yaml↔index 结构性变化、category 自造值 | — |

### 每日信息汇总专用修复

最急迫的修复目标：`finance/每日信息汇总/` 目录下 compiled 页面。

**问题**：`preserve_append_sections()` 保留旧内容中的 `板块归类`/`免责声明`/`Manual Notes` 等 forbidden sections，且无体积门禁 → 污染自我复制。2026-07-03.md = 248KB / 14 Manual Notes / 13 AUTO-END markers。

**修复动作**：
1. ✅ `daily_info_compile.py` 增加 forbidden-section filter（`preserve_append_sections()` 后、`atomic_write_text()` 前）
2. ✅ `daily_info_compile.py` 增加 `--max-page-bytes 60KB` 参数，超限自动分片
3. 一次性清理脚本扫描全部每日信息汇总，清理 forbidden sections + 分片

### 整改项

| # | 内容 | Phase | 状态 | 文件 |
|---|------|-------|------|------|
| 1 | forbidden-section filter | 本周 | ✅ `_filter_forbidden_sections()` 整段丢弃（heading+body）(commit 9e28f423) | `daily_info_compile.py` |
| 2 | --max-page-bytes 体积门禁 | 本周 | ✅ `preserve_append_sections(max_page_bytes=)` 超阈值丢最旧 preserve 段 (commit 9e28f423) | `daily_info_compile.py` |
| 3 | 一次性清理脚本 | 本周 | ✅ 由 `wiki_self_heal.py` step 4 覆盖（见 #4） | `~/.hermes/scripts/cron/wiki_self_heal.py` |
| 4 | 创建 `wiki_self_heal.py`（4 步顺序执行，非 6 组件流水线） | 下周 | ✅ 已落地 `~/.hermes/scripts/cron/wiki_self_heal.py`，09:00/21:00 no_agent 直跑 | `~/.hermes/scripts/cron/wiki_self_heal.py` |
| 5 | 替换 2 条 cron（macwiki-patrol→macwiki-self-heal，no_agent 直跑） | 下周 | ✅ 已落地 `no_agent/wiki-self-heal-{morning,evening}.sh` | cron wrapper |

> v2 规划的 repair_frontmatter/repair_classification/repair_directory（原 #5-#7）已被 v3 极简版替代——改为 1 个脚本 4 步顺序执行，不再拆 3 个独立修复模块。详见 `~/.hermes/plans/wiki-cron-self-heal-v3.md`。

详见 `references/daily-info-forbidden-filter-volume-gate-impl.md`。

### 完整方案

- **v2 方案**（已弃用，6 组件流水线）：详见 `references/wiki-patrol-self-heal-plan.md`。
- **v3 方案**（极简版，1 脚本 4 步顺序执行，no_agent 直跑）：详见 `~/.hermes/plans/wiki-cron-self-heal-v3.md`。

## Wiki Repair Tools (2026-07-02 第一批落地)

第一批 wiki 修复新增了三个工具，位于 `~/.hermes/scripts/rainevo_reading/`：

| 工具 | 用途 | 创建/改造于 |
|------|------|------------|
| `fix_wikilinks.py` | 断裂 wikilink 修复（dry-run / --apply） | P5 |
| `finance_manifest.py --domain` | 多域 manifest 生成（ai/finance/reading/raw/all） | P0 |
| `classify_temp_dirs.py` | 暂存目录自动归类（按关键词匹配添加 category） | P1 |
| `filter_zsxq.py` | 知识星球/雪球 NLP 内容筛选（关键词+启发式过滤） | P3 |

详见 `references/wiki-remediation-tools-2026-07-02.md`。

## Bulk Frontmatter Normalization / Repair

当需要扫描整个 macwiki（或某域）批量统一 frontmatter 字段（status、confidence、tags、type 等）时，走以下**多阶段归一化流程**。

### 适用场景

- 引入新的 status 三态体系（`published` / `draft` / `archive`）后需全量迁移
- 某字段出现多种异体（如 confidence 混用 `"medium"`、`0.95`、`high` 无引号）
- 批量补充缺失字段（frontmatter 有 `---` 但缺少 `status` / `confidence` / `tags`）
- 修复因管线升级导致的前端元数据不一致

### ⚠️ 核心规则

1. **用 ruamel.yaml（round-trip）解析/写回，不用 regex 乱改 frontmatter。** 正则 `s/^status:.*/status: published/gm` 在 flow-mapping 行内写法（`provenance: {... }` 等大键值对象）上会误伤。ruamel 的 round-trip 模式保留注释、缩进、引号风格。
2. **多阶段策略**：dry-run（只统计不写）→ live（批量归一化）→ verification（随机抽样 20-50 篇验证）→ second-pass（修复残留非标值）。
3. **保留 skip list**：日期日志文件（`ai/自动进化/YYYY-MM-DD.md`）、`log.md`、明确声明无 frontmatter 的模板文件，不碰。
4. **数值 confidence 处理**：YAML 中 `0.95` 是 float，`"0.95"` 是 str。统一用 `str(conf_val)` 比较，否则 0.95 与 "0.95" 被判定为不同值导致重复写入。

### 步骤

#### Phase 1: 扫描 + 统计

遍历所有 `.md` 文件，提取 frontmatter 段（`---...---`），用 `ruamel.yaml.YAML(typ='safe')` 加载为 dict。按 domain（ai/finance/reading）和字段值分类计数。

```python
from ruamel.yaml import YAML
yaml = YAML(typ='safe')
data = yaml.load(fm_text)  # → dict
```

**关键跟踪指标：**

| 指标 | 含义 |
|------|------|
| 无 frontmatter 文件 | 不以 `---` 开头，或只有开头没有闭合 `---` |
| 缺 status/confidence 键 | frontmatter 存在但缺少相应字段（管线自动生成但未补全） |
| 非标值 | 不在允许集合内的 status/confidence 值 |
| 解析失败 | Body 中 `<!--` 注释被 ruamel 误解析为 YAML simple key |

#### Phase 2: 定义映射表 — dry-run 确认范围

用 dry-run 模式跑一次，输出 delta 统计。主公确认再进 live。

**典型 status 映射（2026-07-04 实战经验）：**

| 原值 | 映射目标 | 说明 |
|------|---------|------|
| `published` / `verified` | `published` | 已发布 |
| `active` | `published` | 活跃内容等价已发布 |
| `archived` | `archive` | 旧版命名 |
| `superseded` / `stale` | `archive` | 已被替代或过时 |
| `raw` / `unprocessed` / `needs_review` | `draft` | 未完成/待处理 |
| `compiled` | `published` | 编译产物视为已发布 |
| `"待分析"` / `"已定根因"` | `draft` | 中文状态归类草稿 |
| MISSING（无此键） | `draft` | 缺字段默认草稿 |

**典型 confidence 映射：**

| 原值 | 映射目标 | 条件 |
|------|---------|------|
| `"high"` / `high` (bare) | `"high"` | 已正确 |
| `"medium"` / `medium` (bare) | `"medium"` | 已正确（缺省值） |
| `"low"` / `low` (bare) | `"low"` | 已正确 |
| `0.95` (float) | `"high"` | ≥0.95 |
| `0.8`–`0.94` (float) | `"medium"` | |
| `< 0.8` (float) | `"low"` | |
| MISSING（无此键） | `"medium"` | 默认 |

#### Phase 3: 运行 live 归一化

用 ruamel round-trip 模式保留格式：

```python
from ruamel.yaml import YAML
from io import StringIO

yaml = YAML()
yaml.preserve_quotes = True
yaml.indent(mapping=2, sequence=4, offset=2)

data = yaml.load(fm_text)
data['status'] = new_status
data['confidence'] = new_confidence

buf = StringIO()
buf.write('---\n')
yaml.dump(data, buf)
new_fm = buf.getvalue()
```

**关于 preserve_quotes**：设 `True` 会保持原值引号风格（`"published"` vs `published` 在 YAML 语义等价但 grep 显示不同）。不介意差异就保持 True；想统一引号风格则设为 False。

#### Phase 4: Verification

随机抽样 20–50 篇（`random.seed` 固定保证重复性），逐篇解析验证：

```python
VALID_STATUSES = {'published', 'draft', 'archive'}
VALID_CONFS = {'high', 'medium', 'low'}
s = data.get('status')
c = data.get('confidence')
assert str(s) in VALID_STATUSES, f"Bad status: {s}"
assert str(c) in VALID_CONFS, f"Bad confidence: {c}"
```

#### Phase 5: Second-pass

修复残留非标值（如 `stub`、`todo` 等未在第一轮覆盖的边缘值）。同时检查 body 中是否有 `--- type: entity status: stub ---` 嵌入式双重 frontmatter（预存数据问题，报告但不归本流程修复）。

### 边缘案例库（2026-07-04 实战记录）

| 场景 | 表现 | 处理 |
|------|------|------|
| **双重 frontmatter** | body 内含 `--- type: entity status: stub ---`，ruamel 只解析第一个 `---...---` | 需手动删除 body 中的第二个 frontmatter 块 |
| **HTML 注释干扰 YAML** | body 以 `<!-- AUTO-GENERATED...` 开头，ruamel 误认为 simple key | 13/3758 ≈ 0.3% 文件不可解析。退出 ruamel，用 `re.split(r'\n---\n', content, maxsplit=1)` 手动切分 |
| **跨行 flow mapping** | `provenance: {"long_key": "val", ...}` 跨多行 | ruamel round-trip 正常保留；safe_load 可能因行内未闭合引号报错。用 `typ='safe'` 读，round-trip 写 |
| **0.95 数值类型** | `status: published` frontmatter 中 `confidence: 0.95` | ruamel 解析为 float，写入后仍是 `0.95`（YAML 合法），比较时 `str(0.95) != "0.95"` 需注意 |
| **双 frontmatter 产生重复 status** | 如 body 中有第二个 `status: stub`，round-trip 写入后 body 会追加一个 `status: draft` | 无法通过本流程避免——事先 grep 排除有双 frontmatter 的文件 |
| **YAML 损坏 276 文件分布（2026-07-04 全量扫描）** | 168 simple key / 89 block scalar / 13 quoted scalar / 4 alias / 2 block mapping | 根因：`_dump_yaml_item` 用 `json.dumps()` 写 dict 值。见 `references/frontmatter-json-dumps-root-cause-2026-07-04.md` |
| **引号风格不对齐（3,226 页面统计）** | `status`: bare=198, quoted=1,741; `confidence`: bare=191, quoted=1,740 | 批量归一化时统一赋 bare 值（`published` / `draft` / `archive` 等不加引号）。YAML 语义等价但 `grep` 搜索需注意双风格 |

### 参考

- `references/frontmatter-bulk-normalization.md` — 实战记录（映射表、脚本模板、边界案例、3758 文件扫描结果）

## Rainevo Cron-Driven Pipeline Architecture

When building new cron-driven ingestion pipelines (session data extraction, scheduled knowledge distillation, state.db-scheduled processing), see `references/rainevo-pipeline-architecture.md` — it documents the canonical `session_archive_v2.py` template, state.db schema, cron wrapper + jobs.config.json registration pattern, Rainevo CLI subcommand extension, and the task-vs-conversation knowledge capture gap taxonomy.

## Manual Compiled Page Write (when put_page isn't available)

When an agent must write a compiled wiki page but lacks `put_page` MCP access (e.g. only `skill_manage`/`skill_view`/`skills_list` tools are available), the canonical path is the macwiki vault filesystem. The full procedure, frontmatter format, and fallback flow are documented in `references/manual-compiled-page-write.md`.

**Key distinction:** `put_page` via gbrain writes to BOTH the DB index AND the disk file. Direct filesystem write only creates the `.md` file — gbrain embeddings won't update automatically until the next `gbrain sync` or cron cycle. This is acceptable for compiled pages; the DB index lag is bounded by the next sync window.

## Pitfalls

- **Don't edit `templates/` expecting pipeline changes** — it's human-only reference
- **After cross-domain moves, fix frontmatter `domain` field** in relocated files
- **Don't batch-recompile after template changes** unless user asks — "后续自动编译更新就行"
- **macOS provenance attribute** can block `mv`/`cp`/`rm` — use `xattr -d com.apple.provenance` first
- **Domain base prompt must defer to overlay** when hardcoded sections conflict with category-specific structure
- **Cron `no_agent` log empty for wiki compile** — actual output goes to `logs/wiki_compile_router_cron.log`, not the per-job `no_agent` log file
- **review_gate flags intentional behavior changes as regression** — document rationale and override when verified correct
- **`compile_config.py` dataclass default 与 `_shared.py` fallback 必须一致** — quality gate 默认模式在两处定义：`compile_config.py:123` 的 dataclass 默认和 `_shared.py:get_quality_gate_mode()` 的 fallback。历史上曾不一致（dataclass 是 `"hard"` 但 fallback 是 `"shadow"`），commit `8eb42f63` + `eb57f71` 已统一为 `"hard"`。切换 gate 模式时**必须同时检查两处** + `_shared.py` 的 docstring，避免再次漂移。
- **⚠️ macraw 目录迁移 ≠ macwiki 自动同步 — 双 vault 并行不继承** — macraw 和 macwiki 是 `memory/` 下的同级并行目录。迁移 macraw 的目录名/文件名（如 `finance/个股分析/` → `finance/stock-analysis/`）**不会自动影响 macwiki**。macwiki 的目录名由 `wiki_classification.yaml` + `index.md` 定义，不继承 macraw。要同步 macwiki 需要独立迁移方案：同时改 yaml + index.md + compiled 目录 + prompts/ overlay 文件名 + 替换文件内路径引用 + 验证。详见 `references/macraw-macwiki-vault-architecture.md`。实战教训（2026-07-05）：迁完 macraw 36,000 文件后发现 macwiki 仍有 34 个中文目录、9,852 个中文 wikilink、955 个断裂链接。
- **`compile` command cannot target specific stocks** — it scans ALL raw files in the domain (~7 min for 5000+ finance raws), then compiles only those needing recompilation. `--limit` truncates after scan, not before. To force recompile specific stocks: delete their compiled files + clear compiled state entries, then run full `compile`.
- **🚨 `notify-review` contract drift** — `maintenance.py:notify_review()` outputs `path`, `updated`, `stale_days` but consumers read non-existent `title` and `days_since_review` fields, silently outputting `?`. Diagnosis: check consumer's JSON key expectation vs `maintenance.py:308-314` output dict keys. Fix: either add `title` to `notify_review()` output (extract from frontmatter or filename), or update the consumer to use `path` + derive title from filename. 2026-07-04 audit confirmed the drift was live for 3+ days unnoticed.
- **Raw→Compiled mapping uses content parsing, not filename** — raw filenames (e.g. `sz000001-平安银行.md`) don't directly map to compiled filenames (e.g. `000001.SZ-平安银行.md`). The compiler extracts stock code from raw content, not filename. Stock-specific raws live under `raw/stock/<code>/` (numbered files like `112495_000001.md`).
- **`loaded_files[0]` crashes when all raws filtered** — if `_process_stock_raw_group()` filters all raws via `raw_content_mismatch`, `loaded_files` is empty and `loaded_files[0]` raises IndexError. Must guard with `if loaded_files else None` and return skip status. (Fixed in commit `eb57f71`)
- **⚠️ Phase 0 governance pre-flight protocol: must freeze → backup → baseline before any wiki compile pipeline change.** Before modifying compile logic, state files, routing tables, or batch-recompiling: (1) pause all wiki-compile crons (8 jobs, see `references/wiki-governance-preflight-protocol.md`), (2) backup compiled state files + StateIndex, (3) collect baseline metrics (compiled counts, raw counts, state coverage, wild dirs) into a timestamped JSON. Without a baseline you cannot measure the impact — and without backups you cannot roll back. Full protocol with cron IDs, exact backup commands, and baseline JSON template at `references/wiki-governance-preflight-protocol.md`.
- **compiled state coverage < 10% (causes incremental compile stall)** — Active state at `skills/rainevo/memory/.state/compiled_state_finance.json` has only 183 sources (7.4%). StateIndex has 818 entries pointing to legacy `MacClaw/` paths. Diagnosis methodology: `skill://rainevo/wiki_manager/references/state-coverage-debug-methodology.md` (3-layer: content hash → mtime → StateIndex). Full governance plan with phased fix: `~/.hermes/plans/wiki-compile-governance-20260708.md`. 
- **🚨 `cross_references` YAML corruption — root cause is `_shared.py::_dump_yaml_item()`** — The bug is NOT in stock_merge.py per se. `_shared.py::_dump_yaml_item()` (line 200) uses `json.dumps(value, ensure_ascii=False, sort_keys=True)` for **all dict values** in frontmatter (both `cross_references` and `provenance`). This produces JSON-style inline strings like:
  ```
  provenance: {"compiled_at": "2026-06-23T21:21:27+00:00", "final_compile": "llm", ...
    "llm_attempts": [...], ...
  ```
  When the JSON line wraps across multiple lines (natural in editors + pipelines), YAML's parser interprets the continuation lines as a block scalar until it hits a line starting at column 1 (like `<!-- AUTO-GENERATED...`) — which triggers "while scanning a simple key" error. The bug manifests in ALL dict-type frontmatter fields, not just `cross_references`.

  **Fix** (`_shared.py`, 2026-07-04): Replace `json.dumps()` with `_yaml_dump_flow()` using `ruamel.yaml YAML(typ='safe', default_flow_style=True)` to produce genuine YAML flow mapping. Compared to JSON output:
  - JSON: `{"key": "val", "list": ["a", "b"]}` → fragile to line wrapping, escapes `"` differently
  - YAML flow: `{key: val, list: [a, b]}` → valid YAML, parsable even when wrapped

  **Diagnosis**: 276 files have YAML-broken frontmatter from this bug (168 "simple key", 89 "block scalar", 13 "quoted scalar", 4 "alias", 2 "block mapping"). The 168 simple-key failures are all caused by `provenance: {json}` being multi-line, with the body's `<!-- AUTO-GENERATED:WIKI-MANAGER START -->` at column 1 triggering the simple-key parse error. Run:
  ```bash
  grep -rn 'provenance: {' macwiki/ | grep -P '.\n' | head
  ```
  To confirm multi-line provenance JSON.

  **Fix verification**: After patching `_dump_yaml_item`, re-run the broken file scanner:
  ```python
  import pathlib, yaml
  bad = []
  for f in pathlib.Path('$MACWIKI').rglob('*.md'):
      if 'index.md' in f.name or 'log.md' in f.name: continue
      try:
          content = f.read_text()
          parts = content.split('---', 2)
          if len(parts) < 3: continue
          yaml.safe_load(parts[1])
      except yaml.YAMLError:
          bad.append(str(f))
  print(f'Remaining broken: {len(bad)}')
  ```

  See `references/frontmatter-json-dumps-root-cause-2026-07-04.md` for full scan breakdown.
- **Model routing via `WIKI_COMPILE_MODEL_CHAIN` env var** — set to comma-separated `provider/model` list (e.g. `xunfei/astron-code-latest,zai/glm-5-turbo,deepseek/deepseek-v4-flash`). Default fallback chain: xunfei → glm-5-turbo → deepseek (defined in `llm_config.py:542-546`). Per-route overrides: `RAINEVO_BASIC_COMPILE_MODEL_CHAIN`, `RAINEVO_FINAL_COMPILE_MODEL_CHAIN`.
- **🚨 Cron `wiki_compile_router` competes with manual compiles** — The cron runs `wiki_compile_router.py --domains all --tiers all` every 4 hours (01:20, 05:20, 09:20, 13:20, 17:20, 21:20+22:20). It spawns 3+ child `wiki_manager compile` subprocesses that scan/compile the SAME raw/compiled files as any manual compile you launch. **Before any manual pilot/batch recompile, ALWAYS:**  
  1. Kill existing router + child processes: `ps aux | grep wiki_compile_router | grep -v grep` → `kill <ppid> <children>`  
  2. Pause the cron job: `cronjob action=pause job_id=<wiki-compile-all-tiers>`  
  3. Resume cron only after manual compile is fully done  
  Failure to do this causes: (a) 5+ compile processes fighting over same files, (b) infinite re-scan loops, (c) 9+ hour runs that never complete.
- **⚠️ source_category_map 强映射绕过 infer_category（2026-07-05 发现根因）** — `_finance_raw_parent_category()` 在 `source_category_map` 中命中 raw 父目录时，`_resolve_category()` 对于非概念板块**直接返回 mapped category，跳过 infer_category**（`normalizers.py:1168`）。这意味着 raw 文件的内容（个股代码、行业关键词）对分类决策完全无影响。2026-07-05 修复：`知识星球: "每日信息汇总"` 从 `source_category_map` 移除，让知识星球走 LLM 内容分类。诊断：`_finance_raw_parent_category` 返回非空字符串且目标不是概念板块时 → 强映射生效。详见本章「_resolve_category 路由优先链」一节和 `references/source-category-map-routing-deep-dive.md`。
- **⚠️ 编译侧 + 采集侧双路由** — `_resolve_category()`（编译侧）和 `skills/rainevo/scripts/postcrawl_refine.py`（采集侧，`ROUTING_MATRIX` 第 54-65 行）是两个独立的路由决策点。采集侧决定 raw 文件写入哪个 raw 目录，编译侧决定 raw 文件编译到哪个 compiled 分类。两者可能冲突：`postcrawl_refine.py` 将 zsxq 兜底路由到 `每日信息汇总/` raw 目录后，编译侧即使移除了 `知识星球` 映射，仍可能因 `每日信息汇总: "每日信息汇总"` 映射将文件强映射回每日信息汇总。排障时**必须同时检查两处**，不能只看一边。
- **⚠️ wiki_manager 管道将 raw 源文件 dump 到 `每日信息汇总/` 编译目录（2026-07-05 发现）** — 上述强映射机制导致 frontmatter `category: 散户情绪` 的编译产物被写入 `每日信息汇总/` 而非对应分类目录。2026-07-05 审计发现 159/172 文件违规。诊断：扫描 category vs 目录名一致性（见上方「◇ 每日信息汇总目录污染审计」）。预防：编译路由时增加断言——如果 raw 的 `category` 不是 `每日信息汇总`，产物不写入 `每日信息汇总/`；同时 `每日信息汇总/` 只接受 `YYYY-MM-DD.md` 命名格式。详见 `references/daily-info-directory-contamination-audit.md`。
- **delegate_task 做编译会超时** — `delegate_task` 默认 600s 超时，而 `wiki_manager compile` 扫描 5000+ raws 就需要 ~7 分钟。派青龙/玄武做编译任务时，要么用 `background=true` + `notify_on_complete` 走异步模式，要么依赖 cron 管线自动编译。不要派同步 `delegate_task` 执行全量编译——必然超时。如果编译进度已由 cron 覆盖，不应手动派编译任务浪费 token。  
- **库存编译不自动重编** — V3 模板上线后，存量 compiled 页面（69% 仍为旧格式）不会自动刷新。管线只对"新 raw 进来"触发增量编译。批量重编存量页的方式：  
  (A) 删 old compiled + 清 compiled_state → 跑全量 `compile`。2849 个股 ≈ 24h 连续编译
  (B) 用 `~/.hermes/skills/rainevo/scripts/batch_recompile_v3_daemon.py` 后台脚本（2026-06-24 实战）。按 raw 数据量降序，每只 ~20-30s，666 只 ≈ 3.5-5.5h。日志 `/tmp/stock_recompile_{PID}.log`，进度 `/tmp/stock_recompile_progress.json`，支持 `--resume` 断点续跑。
  (C) `delegate_task` 分批定向喂 raw + V3 模板，每批 5-10 只，可控可中断
- **概念题材文件必须 `type: concept`** — 这是管线识别概念页的唯一标记，缺少则不会被自动更新。
- **概念文件名含特殊字符** — DRG/DIP 含 `/`，创建前需 `re.sub(r'[/\\\\:*?\"<>|]', '_', name)` 否则 FileNotFoundError。
- **自包含爬虫+编译脚本**（如散户情绪 `retail_sentiment_a_share.py`）不走中心管线，其 `RAW_ROOT` 和 `COMPILED_ROOT` 路径必须手动对齐 Dual Vault 布局（macraw/macwiki）。2026-06-30 已修复 frontmatter 合规问题：`FRONTMATTER_TEMPLATE` 现生成 `type: analysis` + `title`/`tags`/`category`/`domain`/`provenance` 完整前置元数据。详见 `references/self-contained-crawl-compile-pattern.md`。新建类似脚本时参考 `references/frontmatter-template-for-self-contained-scripts.md`。
- **⚠️ Brain page cleanup 必须精确定位问题范围，禁止过度清理**（2026-06-30 实战教训：主公让清理违规页，我误删了同目录下合规的 06-28/06-29 页）。铁律：① 先确认哪些 page 有问题（查 type/frontmatter 判断合规性），只删有问题的；② 同目录下的合规脑页不动；③ 脑页 soft-delete（72h 可恢复）和文件系统 `.md` 删除是两回事——不确定时优先只删脑页，不动文件系统文件；④ 不要默认"同目录全删"。
- **⚠️ KNOWN_LEGACY_DIRS 设计陷阱：不告警 ≠ 不新增**（2026-07-07 实战教训）— `wiki_self_heal.py` 的 `KNOWN_LEGACY_DIRS` 把 `ai-computing/` 标记为"不告警不删除"，本意是容忍历史遗留。但 legacy 标记只跳过了**告警**，没有阻止**新增文件**。结果 7 月 6 日新编译的 kyber 文件继续写入 `ai-computing/`，无人发现。**正确原则**：① legacy 目录一旦内容迁移完毕，立即从 `KNOWN_LEGACY_DIRS` 移除，让自愈脚本对任何残留/新增告警；② 如果需要保留 legacy 标记，必须同时加**新增文件阻断**（检查文件 mtime > legacy 标记日期则告警）；③ 迁移 legacy 目录后，同步清理约定中心 §2 的历史遗留条目和自愈脚本的跳过规则——三处必须同步。本次修复：`ai-computing/` 从 `KNOWN_LEGACY_DIRS` 和目录检查列表移除，约定中心 §2.2 标题从"15+1"改为"15"，§7.1 删除跳过规则行（commit `577c0dab`）。
- **⚠️ macraw/macwiki 嵌套陷阱的代码层防护（2026-07-07 落地）**— `put_page(slug="macraw/...")` 导致文件嵌套到 `macwiki/macraw/` 是反复复发的系统性 bug（2026-07-03、2026-07-07 两次）。三重防护已落地：① **约定层** §2.0 定义 `$MACRAW_ROOT`/`$MACWIKI_ROOT` 绝对路径常量并标为铁律；② **文档层** 所有 skill 的 macraw 写入指引改为 `write_file` 绝对路径 + 🔴 警告，跨 skill 共享参考 `skill://content-to-wiki/references/put-page-nesting-trap-shared.md`；③ **代码层** `wiki_self_heal.py` Step 1 检测 `macwiki/macraw/` 或 `macwiki/macwiki/` 存在即 P0 告警。**新建写 macraw 的 skill 必须三处同步**：skill 文档用 write_file 绝对路径 + 引用共享陷阱文档 + 自愈脚本已有 P0 告警兜底。验证：`python3 ~/.hermes/scripts/cron/wiki_self_heal.py --mode=incremental` 应输出"全合规 ✅"。
- **compiled manifest 清理路径** — 批量删除 compiled 文件后，必须清理 `~/.hermes/state/rainevo_reading/finance_compiled_manifest.json` 中的对应 entries，否则管线可能跳过重新编译（state 中仍记录 mtime/content_hash 匹配）。清理方法：
  ```python
  import json
  with open(manifest_path) as f:
      data = json.load(f)
  remove_keywords = ['你的删除文件关键词']
  data['entries'] = [e for e in data['entries']
      if not any(kw in e.get('path','') or kw in e.get('title','') for kw in remove_keywords)]
  data['count'] = len(data['entries'])
  with open(manifest_path, 'w') as f:
      json.dump(data, f, ensure_ascii=False)
  ```
  manifest路径：`~/.hermes/state/rainevo_reading/finance_compiled_manifest.json`（2026-06-24 生成，2921 条目，非实时更新）。
- **delegate_task 子代理的 LLM provider 可能不一致** — 子代理运行时不继承主会话的 provider 连接状态（如已认证的会话令牌）。表现为主会话测试 GLM-5-Turbo 正常可用，但子代理报告 `RemoteDisconnected` 或 `不可用`。预防：在 subagent context 中显式指定 fallback chain 或 provider 参数；不相信子代理的"LLM 不可用"报告而不验证。
- **概念目录 prompt 审计** — 创建新 compiled 目录后必须同时创建 `prompts/{domain}/{目录名}.md` 覆盖层。审计命令：
  ```bash
  for d in $MACWIKI/{domain}/*/; do
    bn=$(basename "$d")
    p="prompts/{domain}/$bn.md"
    [ -f "$p" ] && echo "✅ $bn" || echo "❌ $bn (missing prompt)"
  done
  ```
- **AI 域编号 prompt 不匹配**（2026-06-24 发现）— AI 域 8 个目录有编号式 prompt（`01-AI技术与模型.md`）但 `_load_prompt()` 按目录名加载，不匹配。修复方式是创建同名无编号文件（内容从编号文件复制）。编号文件保留不动。
- **⚠️ gbrain `put_page` 可覆盖编译管线输出** — 外部的 gbrain `put_page` 调用（如 `capture-cli`）会覆盖每日信息汇总编译管道写入的文件。2026-06-30 实际发生：晚间编译成功产出 23KB，但随后 `capture-cli` 在 00:17 导入时覆盖为 1.5KB 空壳。空内容保护（commit `4bae0afd`）只能防范**编译脚本自身**产出空内容，**无法防范非编译写入**（如 gbrain `put_page`）。如果 compiled 页面突然变空，检查 frontmatter 的 `captured_at` 和 `source` — 若显示 gbrain/capture-cli 来源，说明覆盖来自外部。详见 `references/gbrain-put-page-overwrite-2026-07-01.md`。
- **⚠️ `_run_structure_audit` 跑在错误的时间点 — daily_info_compile 无写入前 LLM 审阅** — `_run_structure_audit()` 定义于 `daily_info_compile.py:1278`。⚠️ **2026-07-04 朱雀验证纠正**：它不是完全死代码——`daily_info_daily_cron.py` 实际存在于 `~/.hermes/skills/rainevo/scripts/daily_info_daily_cron.py`（原分析误称已不存在），`_run_structure_audit` 在 `daily_info_daily_cron.py:396-397` 被调用。但审计跑在 **post-write** 阶段（文件已通过 `atomic_write_text` 写入后才审计），且结果仅 informational-only（`daily_info_daily_cron.py:421-427` 明确 `not blocking — delivery continues`）。所以审计能发现问题但无法阻止污染落地。需要将审计调入 `atomic_write_text()` 之前才能发挥阻断作用。
- **⚠️ 每日信息汇总体积超标** — `每日信息汇总/` 下 compiled 页面常远超过 50KB 上限。2026-07-04 审计实测：`2026-06-28.md` = 534KB，`2026-06-29.md` = 176KB，`2026-07-03.md` = 295KB。14 个文件中 5 个超过 100KB。单页太大导致 LLM 读取时 token 耗尽（AI 编译目的受损）。根本原因：每日累计追加（`preserve_append_sections`）未设体积门禁，交易日数据堆积不触发自动分片。需要`daily_info_compile` 加 `--max-page-bytes` 参数，超限时自动拆为早间/午间/晚间或按日分页。
- **Wiki 编译不需要文件系统备份** — 主公 2026-07-01 明确偏好：wiki 文件修改前不需要备份。`daily_info_compile.py` 的 `atomic_write_text` 使用原子 tmpfile+rename（安全防部分写入）。手动备份（如 `/tmp/macwiki_fix_backup/`）不必要，应跳过。如担心恢复，依赖坚果云历史版本或 git 记录即可。
- **批量处理 [!gap] 方案 A+C** — 76% 的纯模板 gap 可批量替换为 `[!data_missing]`，24% 有具体提示的需人工补填。详见 `references/gap-placeholder-batch-strategy.md`。辅助脚本：`scripts/patch_macwiki_gaps.py`、`scripts/analyze_gaps.py`、`~/.hermes/scripts/generate_priority_list.py`。
- **`fix_wikilinks.py` 需要 Python 3.10+** — 该脚本使用 `str | None` 语法（PEP 604，Python 3.10+），macOS 系统默认 Python 3.9 会报 `TypeError: unsupported operand type(s) for |: 'type' and 'NoneType'`。运行时必须用 `python3.11` 或更高版本。检查：`python3 --version` 确认 >= 3.10，否则用 `python3.11 fix_wikilinks.py`。
- **手动健康巡查不依赖 `wiki_health_patrol.py`** — 当需要手动做 ad-hoc 健康度检查（如巡检 cron 异常前的快速排查），可使用 4 项手检流程：① 查 wiki 编译 cron job 最近状态（`hermes cron list`）；② dry-run 运行 `fix_wikilinks.py` 查断裂链接；③ 检查各域 `index.md` 是否存在且非空；④ 扫描 compiled 目录下 <100 字节的疑似空文件。详见 `references/manual-health-patrol-reference.md`。

### Hardcoded `SYSTEM_PROMPT` drift pitfall (2026-06-15 case)

`daily_info_compile.py:989-1053` is a **hardcoded `SYSTEM_PROMPT` string** — NOT a file in `prompts/finance/每日信息汇总.md`. This bypasses the documented two-layer overlay system. Symptoms seen in 06-15 file:

- LLM treats the example template (wrapped in ``` ``` ``` code fence) as **literal output**, so the file is wrapped in ``` ``` ``` fences
- LLM obediently emits `## 板块归类` / `## 摘要` / `## 关键信息` / `## 来源锚点` / `免责声明` because the example template asks for them
- LLM emits 16 chapters (一到十六) instead of 10 because prompt says "编号按前文递增" with no upper bound
- Drift compounds: 06-07 (clean) → 06-10 first wrap appears → 06-13 onwards has forbidden sections → 06-15 has all of them

**Mandatory checks when writing/editing a hardcoded `SYSTEM_PROMPT`:**

1. **Do not wrap the example template in ``` ``` ``` code fence** — LLM copies the fences into the final output. Use indented plain text or `text` block instead.
2. **Explicitly list forbidden sections** with `## 不要输出` enumeration rather than relying on absence from the example.
3. **Set hard upper bounds on chapter count** (e.g. "严格 10 个一级主题，`## 一、` 到 `## 十、`，不输出第十一章").
4. **Forbid any post-END content** ("不要输出 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 之后任何内容").
5. **Audit existing files for the drift** before patching the prompt: `grep -E '^```$|## 板块归类|## 摘要|免责声明' <file>`.

**If the prompt really needs to live in code (not the overlay tree):**

- Add a comment block at the top: `# This is a hardcoded prompt; do NOT migrate to prompts/ tree without coordinating with wiki-content-management. See references/daily-info-template-drift-2026-06-15.md for context.`
- Add a unit test that asserts the prompt's forbidden-token set is empty (see case study).
- Wire a daily/weekly `template-audit` cron that compares last N days' compiled files' structure to the target template.

See `references/daily-info-template-drift-2026-06-15.md` for the full case study.

### 🔄 `板块归类` lifecycle contamination (2026-07-04 finding)

Even after the SYSTEM_PROMPT was fixed (rule 6: "不要输出板块归类"), actual compiled pages **still contain forbidden sections**. Audit of `2026-07-04.md`: every one of its 7 topical sections has a `### N.4 板块归类` subsection. This is NOT an LLM compliance failure — it's a **pipeline lifecycle issue**:

1. The SYSTEM_PROMPT forbids `板块归类` in the LLM output
2. The LLM correctly omits it during `compile_shard() + reduce_final_batches()`
3. But `preserve_append_sections()` re-appends old content from the **previous day's** compiled page (including its `板块归类` subsections)
4. On the next compile cycle, those re-appended sections become part of the base content that `preserve_append_sections` finds and re-preserves again
5. Escalation: `2026-07-03.md` has **14 `Manual Notes`** and **13 `AUTO-END` markers** — indicating repeated `preserve_append_sections` over many compile cycles

**Root cause**: `preserve_append_sections()` operates by preserving content after END markers and PRESERVED_APPEND_HEADINGS, but has **no filter** to strip known-forbidden section headers (`板块归类`, `免责声明`, etc.) from the preserved content. Once a forbidden section enters the preserved zone, it self-perpetuates across compile cycles.

**Diagnosis**: `grep -c '板块归类' finance/每日信息汇总/*.md` to measure contamination. `grep 'Manual Notes'` to measure preserved-section duplication.

**Fix paths**:
- A) ✅ **Live (commit 9e28f423)** — `_filter_forbidden_sections()` 在 `preserve_append_sections()` 内部运行，整段丢弃 forbidden H2（板块归类/免责声明/Manual Notes/当日编译记录 等 heading + body 一起删）；另加 `--max-page-bytes`(默认 60KB) 整页硬上限，超阈值从最旧 preserve 段开始丢弃
- B) Replace `preserve_append_sections()` with `_run_structure_audit()` → auto-clean approach: audit flags forbidden sections, a deterministic clean step removes them
- C) Short-term: manually purge all `板块归类` and `Manual Notes` from existing daily info pages, then deploy fix A to prevent re-entry.

## LLM Audit 兜底审查模式 (2026-06-15 落地，2026-07-04 朱雀验证纠正)

`_run_structure_audit()` 定义于 `daily_info_compile.py:1278`。⚠️ **2026-07-04 朱雀验证纠正**：它不是完全死代码。`daily_info_daily_cron.py` 实际存在于 `~/.hermes/skills/rainevo/scripts/daily_info_daily_cron.py`（原分析误称\"已不存在于磁盘\"），`_run_structure_audit` 在 `daily_info_daily_cron.py:396-397` 被调用。但审计跑在 **post-write** 阶段（文件已通过 `atomic_write_text` 写入后才审计），且结果仅 informational-only（`daily_info_daily_cron.py:421-427` 明确 `not blocking — delivery continues`）。所以审计能发现问题但无法阻止污染落地——效果上等价于没有有效审计。

**`main_batched` 流程（当前 daily_info_compile 主力入口）无 LLM 审阅环节：**

```
compile_shard (LLM) → reduce_source_batch → reduce_final_batches (LLM)
→ preserve_append_sections() (Python 脚本内容拼接) → write file
```

`preserve_append_sections()` 是纯 Python 内容保留逻辑，不经 LLM 审阅即落地。这意味着 commit c6e79b54 等脚本级修改可直接改动 compiled 文件，没有第二 LLM 兜底。

**如果需要重新挂入审计**: 修改 `main_batched` 流程，在 `preserve_append_sections()` → `atomic_write_text()` 之间插入 `_run_structure_audit()` 调用；或重建编排脚本。派朱雀出方案。

以下为历史设计和主公决策记录，供参考但**不要假设审计当前实际在运行**。

LLM 编译产物的"LLM 自由发挥"风险无法靠 prompt 硬约束完全消除（Xunfei 等模型在 10 章骨架上仍偶发"编号格式"而非"章节格式"漂移）。**class-level 解法是双 LLM 架构：生成 LLM 写，第二 LLM 审**。

### 三件套

1. **审查函数 hook** — 编译主流程（compile → finality_scan）后增加 `_run_deepseek_audit(day, compiled_page_text) → dict` 阶段，调用第二 LLM（`deepseek/deepseek-v4-flash` 走 `route="finality"` 路由），要求输出严格 JSON：

   ```json
   {
     "pass": true|false,
     "severity": "none|low|medium|high",
     "issues": [...],
     "checks": {
       "has_exactly_10_h2_sections": true,
       "h2_numbering_is_chinese_one_to_ten": true,
       "forbidden_sections_absent": true,
       "no_code_fence_wrapper": true,
       "frontmatter_tags_clean": true,
       "frontmatter_owner_absent": true,
       "no_content_after_end_marker": true,
       "topic_clustering_financially_coherent": true
     },
     "section_headings": ["## 一、...", ..., "## 十、..."],
     "suggested_fix": "短建议（不输出完整正文）",
     "model": "deepseek/deepseek-v4-flash",
     "retries": 0,
     "error": null
   }
   ```

2. **失败策略** — 推荐**选项 D：审查失败阻塞 deliver，本地文件保留**。理由：审查形同虚设 = 失败也推送飞书；本地保留以便朱雀事后分析、源 raw 仍可补跑。
   - **不要 auto-repair**：让审查 LLM 直接替换原输出会让"审查"变成"二次生成"，不可控。
   - **不要仅 warning**：与"阻塞"同效于放任漂移。
   - dry-run 模式下不阻塞（dry-run 本来就不发飞书）。

3. **集成到 summary JSON + wrapper** — `daily_cron_summary.json` 顶层加 `audit_blocked: bool` + `audit: dict`；`steps[]` 加 `{name: "deepseek_audit", ...}` 阶段。wrapper 层读 `audit_blocked` 决定是否阻塞飞书投递；本地文件无论如何已写入。

### 失败兜底

- **DeepSeek API 超时/429/5xx**：非 dry-run fail-closed（阻塞 deliver），summary JSON `audit.error` 记录
- **JSON 解析失败**：视为 `pass=False, severity=high, issues=["llm_parse_error"]`，同样阻塞
- **timeout 120s**（审查不能阻塞整个编译太久）
- **retry 3 次，指数退避**

### 与现有 finality_scan 的关系

- **保留** `scan_compiled_finality` / `_run_finality_scan`：确定性本地规则（正则匹配、H2 数量、forbidden token 黑名单）
- **新增** `_run_deepseek_audit`：语义结构判断（主题聚类、金融行业逻辑、章节语义合理性）
- 二者**串行**：`finality_scan` 先跑（快速失败本地规则）→ `deepseek_audit` 跑（语义判断）

### 必跑测试（落地 commit `a4f6219` 已含）

| 测试 | 断言 |
|---|---|
| `test_deepseek_audit_blocks_on_artifact_drift` | 模拟含 ` ``` ` + 板块归类 的产物，mock DeepSeek `pass=False` → `audit_blocked=True` |
| `test_deepseek_audit_passes_on_clean_compile` | 06-07 风格产物，mock DeepSeek `pass=True` → `audit_blocked=False` |
| `test_deepseek_audit_fail_closed_on_api_error` | mock DeepSeek 超时 3 次 → 非 dry-run 模式 `audit_blocked=True` + `audit.error` 有内容 |
| `test_deepseek_audit_dry_run_does_not_block` | dry-run 模式下即使 audit fail 也不阻塞 |

### 历史回溯（只读）

主公 2026-06-15 提示"模板漂移已久"——首次接入 audit 时**应一次性回溯审查最近 5-10 个历史文件**，生成结构问题报告（如 `/tmp/deepseek_audit_history_<date_range>.md`）。**不**自动修复，**不**覆盖历史。

### 三窗口统一接入

- morning / midday / evening 三个窗口**全部**加 audit，不只是 evening（每个窗口都可能重新编译并覆盖当日页面）
- evening 的 `important_report` 在 audit 之后跑

### 主公决策链（2026-06-15）

1. 主公先派朱雀出方案（明确不执行、不提交）
2. 朱雀给推荐选项 D + 推荐理由
3. 大象给主公呈现朱雀建议 + 选项 A/B/C
4. **主公选 D**（按 Pitfall "朱雀方案默认落地"边界执行）
5. 大象派青龙执行（朱雀方案已出，跨过"困难任务"边界）
6. 青龙走 review gate + auto commit

**关键纪律**：双 LLM 审查不是"系统更稳"的口号，而是**对单 LLM 自由发挥风险的工程化防御**。任何走 LLM 编译的链路（不仅是 daily_info），如果涉及"模板必须严格"或"结构必须合规"的诉求，都应考虑这套模式。

### ⚠️ 2026-06-15 事后纠正：审计从 blocking 改为 informational-only（2026-06-15 确认不完整）

主公 2026-06-15 明确指示：**"不要固定要多少个章节，这是不对的，修改审计"**。实际落地发现：

1. **章节数量不应强制** — 当天素材覆盖多少主题就输出多少章节，不应因为不足 10 个就 blocking
2. **DeepSeek 审计模型自行判 blocking** — 即使 audit prompt 将所有规则设为 severity=warning，模型仍可能基于自身判断返回 severity=blocking
3. **最终方案：审计完全 informational-only** — `daily_info_daily_cron.py` 中 audit 不设置 audit_blocked=True，不设置 ok=False，仅打日志记录发现

落地改动（commit 7fee0dd）：
- `daily_info_daily_cron.py`：审计逻辑改为 `print("[daily_info_daily_cron] Audit found issues ... not blocking -- delivery continues")`，不阻塞
- `daily_info_compile.py` SYSTEM_PROMPT：去掉"必须严格输出10个"，改为"根据当天素材覆盖的主题输出合理数量的主题章节，最多不超过12个"
- `daily_info_compile.py` audit prompt：去掉"章节不足10个→blocking"规则；所有规则降为 severity=warning

- **这意味着选项 D（审查失败阻塞 deliver）不再适用。** 如果后续需要恢复 blocking，必须另建独立的、不依赖 LLM 判断的确定性规则（如 min_sections / max_sections 配置化检查），而不是让 audit LLM 判断是否 blocking。

#### 额外教训：禁止内容类型不应硬编码到编译/审计 prompt（2026-06-16 强化）

即使审计改为 informational-only，编译和审计 prompt 中**硬编码禁止的内容类型仍会制造问题**：

- **SYSTEM_PROMPT** 和 **审计 user prompt** 中列出"小作文/段子群总结、当日编译记录"为禁止章节
- 原始素材自然包含这些内容（每日快讯中的群聊总结、编译元数据）
- 编译模型可能因为 prompt 要求而主动过滤掉这些内容，或产生冲突的章节结构
- 审计模型发现这些章节后仍然标记为`severity=blocking`（即使外层逻辑不阻塞 deliver）

**修法（commit `5aa063f` 落地）：**
- SYSTEM_PROMPT rule 7：从"不要输出小作文/段子群总结、当日编译记录或任何 END 标记之后的内容"改为"不要输出 END 标记之后的内容。如果原始素材有「小作文/段子群总结」「当日编译记录」等直接引用，可以保留作为附注章节。"
- 审计 user prompt rule 5：从禁止列表中删除"小作文、段子群总结、当日编译记录"

**关键原则：** 编译/审计 prompt 中禁止的内容类型应该是**不来自原始素材**的（如免责声明、板块归类、来源锚点），而不是**原始素材中天然存在**的。后者应允许保留为附注章节。

#### Informational-only 模式的未完成缺陷：returncode 传播

2026-06-15 实测确认：虽然 audit 逻辑改为了不阻塞的 informational-only，但 `_run_deepseek_audit` 内联函数仍然返回 `"ok": false, "returncode": 1`。`daily_info_daily_cron.py` 的步骤执行器将该 returncode 传播到整体脚本出口。因此：

- 审计不再阻塞 deliver（飞书消息正常发送）
- **但 cron job 仍以 `exit code 1` 失败**（Hermes cron 引擎将 returncode != 0 视为任务失败，发送 `⚠️ Cron job failed` 通知）
- 主公看到的是"cron 失败"通知，但实际编排已成功、页面已写入

**需要修复**：审计步骤的 wrapper 应在 informational-only 模式下显式将 returncode 设为 0，即使 deepseek 返回 `pass=false`。改动点在 `daily_info_daily_cron.py` 的 `_run_deepseek_audit` 外部包装逻辑中。

### 🚧 未完成：路由三档化（2026-06-15 主公确认仍不正确）

`classify_shards_difficulty()`（daily_info_compile.py 第598-640行）仍然只有两档（前10% hardest→DeepSeek，其余→讯飞）。主公在 2026-06-15 晚编译失败排查中明确询问"你有按这个路由设置吗"，确认**三档路由（简单→讯飞 / 中等→glm-5-turbo / 困难→deepseek）尚未实际 rewrite**。

当前两档 vs 要求的差异：
- **简单→讯飞**：90% shards 正确 ✅
- **中等→glm-5-turbo**：❌ 完全缺失 —— glm-5-turbo 仅作为 xunfei 失败后的 fallback，不作为独立路由目标
- **困难→deepseek**：⚠️ 仅 top 10% 最难的 shards 走 deepseek，且 final reduce 硬编码 `zai/glm-5-turbo` 而非 deepseek

需要后续派青龙补上 `classify_shards_difficulty()` 的 rewrite（三档分值切割 + medium_model 参数 + args 扩展）。
