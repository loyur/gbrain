# macwiki 中文→英文目录名迁移实战（2026-07-05）

> Compiled vault 侧目录迁移方案，涵盖 32 个中文目录 → 英文、277 处代码硬编码引用替换。

## 背景

Hermes 双 vault 知识库在 macraw（原始素材）完成英文 slug 迁移后，macwiki（编译成品）仍维持全中文目录名。

**macwiki 现状**：
| 域 | 目录数 | 文件数 | 中文目录占比 |
|---|---|---|---|
| ai | 11 | ~369 | 100% |
| finance | 14 | ~3,196 | 100% |
| reading | 7 | ~50 | 100% |
| optics | 0 (1 file) | 1 | 无需迁移 |
| **总计** | **32** | **~3,805** | **100%** |

## 目录映射表

### ai/ (11 个)

| 中文(当前) | 英文(目标) |
|---|---|
| AI技术与模型 | ai-tech-models |
| Agent与自动化系统 | agent-automation |
| AI工程与工具链 | ai-engineering-toolchain |
| 记忆系统 | memory-system |
| AI产品与应用 | ai-products-apps |
| AI基础设施 | ai-infrastructure |
| 治理安全与评测 | governance-safety-eval |
| Agent运行经验 | agent-operational-experience |
| AI热点与信息 | ai-trends-info |
| 自动进化 | auto-evolution |
| 工作流程 | workflows |

### finance/ (14 个)

| 中文(当前) | 英文(目标) |
|---|---|
| AI算力 | ai-computing |
| 个股分析 | stock-analysis |
| 交易规则 | trading-rules |
| 周期行业 | cyclical-industries |
| 宏观研究 | macro-research |
| 政策 | policy |
| 散户情绪 | retail-sentiment |
| 新能源 | new-energy |
| 方法论 | methodology |
| 每日信息汇总 | daily-digest |
| 每日简报 | daily-briefing |
| 消费医药 | consumer-healthcare |
| 金融地产 | finance-real-estate |
| 高端制造 | advanced-manufacturing |

### reading/ (6 个)

| 中文(当前) | 英文(目标) |
|---|---|
| 个人成长 | personal-growth |
| 人文历史 | humanities-history |
| 商业管理 | business-management |
| 投资理财 | investing-finance |
| 科技前沿 | tech-frontiers |
| 跨分类随机 | cross-category |

## 硬编码代码引用（277 处，40 个文件）

这是迁移中最耗时的阶段。覆盖 40 个 Python 文件：

**编译主路径**（~200 处，按优先级排序）：
| 文件 | 核心改动 |
|---|---|
| `compiler.py` | `"个股分析"` 常量、`"记忆系统"`、`"AI算力"` 内联比较 → 6 处 |
| `normalizers.py` | `"宏观研究"`, `"新能源"`, `"个股分析"`, `"每日信息汇总"`, `"AI算力"` 等 → 30+ 处 |
| `ingest.py` | 15 处 fallback category 字面量 |
| `ingest_news.py` | 20+ 处关键词→category 映射 |
| `cleanup_expired.py` | TRANSIENT_DIRS / TARGET 常量 → 8 处 |
| `batch.py` / `stock_merge.py` | DAILY_INFO_CATEGORY / STOCK_MERGE_CATEGORY 常量 |
| `daily_info_compile.py` | 路径字符串 5 处 |
| `collect_reading_sources.py` | DAILY_CATEGORIES 列表 20 处 |
| `decompose.py` | 4 处 |
| 其余 20+ 文件 | 路径/常量各 1-5 处 |

**test fixtures**（~60 处）：
| 文件 | 处数 |
|---|---|
| `test_concept_flatten.py` | ~25 |
| `test_daily_info_template.py` | ~15 |
| `test_stock_compile_ownership.py` | ~10 |
| `test_section_merge.py` | ~5 |
| `test_weixin_llm_classify.py` | ~5 |
| 其他 | ~5 |

**策略**：按 A→F 分类（yaml-driven→常量→路径→比较→parts→test fixtures），逐个文件 patch，不要全局 sed。

## 其他需同步的文件

### 1. wiki_classification.yaml（1 个文件，6 个区块）
- `domain_categories` → value 全改英文
- `categories` → key 全改英文
- `category_rules` → key+value 全改英文
- `source_category_map` → value 全改英文
- `category_aliases` → key&value 全改英文
- `concept_wikis` / `concept_map` → 内部 key 全改英文

### 2. prompts/ overlay 文件（~30 个文件）
`_load_prompt(domain, category)` 按 `prompts/{domain}/{category}.md` 路径查找 overlay 文件，**文件名必须与 category 新值完全一致**。

### 3. index.md 文件（3 个域各 1 个）
wikilink 路径 `[[旧中文目录/|...]]` → `[[英文目录/|...]]`

## 核心发现

1. **文件名几乎不需要改**：3,805 个文件中大多数是股票代码格式 (`000001.SZ-平安银行.md`) 或 slug 格式，中文仅在文件名中作为注释字符，系统靠 frontmatter `category` 字段和目录名识别分类。
2. **prompts/ 的 overlay 文件名是唯一需要改中文文件名的**：~30 个文件，与 category 值严格绑定。
3. **optics/ 域独立于编译流水线**：域外域，只有 1 个文件 `optical-interconnects.md`，frontmatter 中 `domain: optics`，不参与编译路由，不需要迁移。
