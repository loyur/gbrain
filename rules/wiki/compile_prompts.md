---
title: Wiki 编译 Prompt 规则
type: procedure
domain: rules
category: wiki
created: 2026-05-17
date: 2026-05-17
tags: [wiki, compile, prompts, llm, rainevo]
---

# Wiki 编译 Prompt 规则

> 来源：`skills/rainevo/wiki_manager/llm_adapter.py`（`_SYSTEM_PROMPT`）
>         `skills/rainevo/wiki_manager/prompts/`（各 domain + category 模板）

## 通用编译约束

来源：`llm_adapter.py` `_SYSTEM_PROMPT`、`compiler.py` `DEFAULT_RAINEVO_COMPILE_CONTEXT`

- 输出中文，人机共读，结构清晰，可追溯
- 只基于输入素材总结，**不得编造事实**
- **禁止输出思考过程、推理步骤、自我分析**，只输出编译后的结构化内容
- 不要输出 frontmatter，不要输出代码块包裹
- 不要重复输出 H1 标题
- 如果素材不足，明确写"素材不足"
- 如果结构化分析与 raw 素材冲突，以 raw 素材为准，并标注张力

## 页面类型（type）

来源：`llm_adapter.py` `_SYSTEM_PROMPT`

- `concept`：概念/方法论（如"均线策略"、"风险平价"）
- `entity`：实体/个股/板块（如"贵州茅台"、"AI板块"）
- `analysis`：分析报告（宏观分析、行业研究、复盘）
- `procedure`：流程/规则（交易规则、操作流程、配置步骤）
- `source-summary`：素材摘要（研报、新闻、政策文件摘要）

## 知识质量标记（Obsidian callout）

来源：`llm_adapter.py` `_SYSTEM_PROMPT`

- `> [!gap]` 信息不足时：此处缺少XX证据，待补充
- `> [!contradiction]` 发现矛盾时：素材A提到X，但素材B显示Y
- `> [!stale]` 信息可能过时时：最后更新于YYYY-MM，可能需要刷新

没有问题时不要强行标记。

## 各 Domain Prompt 模板约束

### Finance

来源：`prompts/finance.md`、`prompts/finance/个股分析.md`

通用结构（`prompts/finance.md`）：
- `# {title}` → `## 摘要` → `## 关键信息`（按主题分 2-4 节）→ `## 来源锚点` → `## 板块归类`
- 偏实战表达
- 归类板块固定为传入的 `{category}`

个股分析模板（`prompts/finance/个股分析.md`）：
- 同一 `stock_code` 有多 raw 时输出 canonical_stock 页面，服务稳定画像
- 每条重要结论带 `[S1]` / `[S2]` 来源编号，不把不同日期、不同来源的事实合并成无锚点结论
- 素材标题、股票代码、公司业务或来源内容互相冲突时，必须显式写入 `## 冲突与待核实`，不自行修正事实

### AI

来源：`prompts/ai.md`

所有 AI 域页面结构：
- `# {title}` → `## 摘要` → `## 关键信息`（按主题分 2-4 节）→ `## 来源锚点` → `## 板块归类`
- 归类板块固定为传入的 `{category}`

### Reading

来源：`prompts/reading.md`

所有 Reading 域页面结构：
- `# {title}` → `## 摘要` → `## 关键信息`（按主题分 2-4 节，可含核心观点、金句摘录、个人感悟）→ `## 来源锚点` → `## 板块归类`
- 偏笔记和感悟风格
- 归类板块固定为传入的 `{category}`

## 系统 context 注入

来源：`compiler.py`（`CONTEXT_SEED_SECTION_HEADINGS`、`DEFAULT_RAINEVO_COMPILE_CONTEXT`）

编译器支持通过 `--context-seed` 参数传入额外规范。默认的 `DEFAULT_RAINEVO_COMPILE_CONTEXT` 包含：
- 目录规范（raw/compiled 路径约定、category 固定）
- Frontmatter 标准（编译器负责 frontmatter，LLM 正文不得输出）
- 输出结构要求（中文 Markdown、必需章节）
- 验收标准（不编造、素材不足写清楚）

管道脚本 `wiki_pipeline.sh` 默认使用 `templates/dispatch-seed-rainevo.md` 作为 context seed。

## Domain 预定义分类

来源：`core.py` `CATEGORY_RULES`、`FINANCE_CATEGORIES`、`AI_CATEGORIES`、`READING_CATEGORIES`

### AI 域分类
`系统架构`、`技能模块`、`记忆系统`、`金融系统`

### Finance 域分类（大类 + 市场个股目录 + 概念 WIKI）

来源：`config/wiki_classification.yaml` `finance.concept_wikis`

Finance 域采用**大类目录 + 市场个股目录 + 概念 WIKI 文件**结构。raw 可以保留 `raw/<大类>/<细分>/` 组织方式，但 compiled 禁止继续创建细分目录：

- 大类索引：`compiled/<大类>/README.md`
- 概念页：`compiled/<大类>/<概念>.md`
- A 股个股页：`compiled/个股分析/<stock_code>-<stock_name>.md`
- 港股个股页：`compiled/个股分析/港股/<stock_code>.HK-<stock_name>.md`
- 美股个股页：`compiled/个股分析/美股/<ticker>.US-<stock_name>.md`
- 台湾股个股页：`compiled/个股分析/台湾股/<stock_code>.TW-<stock_name>.md`

| 大类 | 概念 WIKI 候选 |
|------|------|
| `宏观研究` | 券商研报、宏观经济、政策研判、每日资讯 |
| `AI算力` | AI芯片、光模块、CPO、数据中心、服务器、AI服务器、算力租赁、PCB、铜缆高速连接、HBM、SiC第三代半导体、液冷、玻璃基板、铜箔 |
| `新能源` | 储能、光伏、锂电 |
| `消费医药` | 医药、消费电子、白酒、零售 |
| `高端制造` | 军工、机器人 |
| `周期行业` | （按映射补全，默认不强制新建） |
| `金融地产` | 银行、券商、保险、地产 |
| `行业基本面研究` | AI产业、券商研报、医药、半导体、周期、新能源、消费、通信 |
| `个股分析` | A 股个股页平铺；港股、美股、台湾股分别放 `港股/`、`美股/`、`台湾股/` 子目录 |
| `QMT实盘` | 交易策略、系统部署、风控 |
| `交易规则` | （平铺，无子类） |
| `系统运维` | （平铺，无子类） |
| `投资复盘` | 清仓复盘、月度复盘 |
| `市场热点` | 每日复盘、资金流向、题材轮动 |
| `方法论` | 参考、学习笔记、方法论、每日感悟 |

- 编译器通过 raw 路径、标题和关键词推断概念 WIKI，并写入大类目录下的同名 `.md` 文件
- 公司事实、订单、财报、产品、产能、客户 → 个股 WIKI
- 行业趋势、技术路线、政策、供需、价格、产业链变化 → 细分概念 WIKI
- 同时命中公司和概念 → 两边分别提炼，并建立互链
- Tushare 只作为候选/初始题材，不直接决定本地大类；未命中映射的高热概念进入 pending 清单等待人工归类
- 旧分类名称（`宏观分析`、`研报政策`、`AI板块`、`半导体板块`、`新能源板块`）已迁移并废弃，作为别名仅用于来源兼容

### Tushare 概念题材源

主数据源：
- `dc_concept`：东方财富概念题材列表，字段包括 `theme_code`、`name`、`hot`、`strength`、`lead_stock` 等。官方文档：https://tushare.pro/document/2?doc_id=421
- `dc_concept_cons`：题材成分股，字段包括 `ts_code`、`name`、`theme_code`、`industry`、`reason`、`hot_num` 等。官方文档：https://tushare.pro/document/2?doc_id=422

可选补充：
- `kpl_concept` / `kpl_concept_cons` 可作交叉参考；`kpl_concept_cons` 官方提示源站改版后暂无新增数据，不作为主源。

落地方式：
- `config/wiki_classification.yaml` 的 `finance.concept_map` 负责把 Tushare/外部概念名归入本地 `<大类>/<概念>.md`
- `finance.pending_concept_policy` 定义未命中映射的高热概念进入候选清单，不自动创建本地大类

### Reading 域分类
`投资理财`、`商业管理`、`科技前沿`、`人文历史`、`个人成长`、`随笔杂记`

## Circuit Breaker 状态

来源：`llm_adapter.py`

- 连续失败阈值：3 次
- 窗口期：300 秒（连续失败 3 次 / 300s 窗口则触发熔断）
