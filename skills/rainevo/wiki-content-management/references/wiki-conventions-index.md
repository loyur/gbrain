# macwiki 约定速查中心

> 所有 macwiki 目录、命名、模板、分类规则的单一权威源。
> 版本：1.0.0 — 最后更新：2026-07-07
> 修改规则时: 先更新本文件 → 再同步到相关 skill 的引用 → 最后同步到 wiki_self_heal.py 的配置表。
> rules/*.md 是本系统的元规则顶层，本文件是 macwiki 业务层规则。

---

## 一、四条铁律（不可违反）

1. **macraw=源文档，macwiki=人机共读** — macraw 存完整原文，不可修改/删除/移动；自愈只作用于 macwiki
2. **先读再编译，不机械添加** — 任何写入前先 `read_text()`/`get_page()` 读原文，理解结构后再决定如何融合
3. **不覆盖，必须编译融合** — `put_page` 是覆盖操作，必须读→分析→修改→合并→写回，每文件只写一次
4. **最后编译必须经过 LLM 分析** — 不要怕浪费 token。任何编译产物的写回前，必须由 LLM 理解全文后再做融合决策，确保过时标签、冲突标记、优先级编排正确。纯脚本的机械拼凑禁止作为最终输出。

---

## 二、目录结构

### 2.0 物理路径常量（铁律 — 防嵌套）

```
MACWIKI_ROOT = ~/.hermes/skills/rainevo/memory/macwiki
MACRAW_ROOT  = ~/.hermes/skills/rainevo/memory/macraw
```

两个目录**平级**，互不嵌套。所有 skill 文档写 macraw 时**必须用绝对路径** `$MACRAW_ROOT/...`，禁止用 `put_page(slug="macraw/...")`（会嵌套到 `macwiki/macraw/`）。

自愈脚本 Step 1 检测 `macwiki/macraw/` 存在即告警（P0 非法嵌套）。

### 2.1 顶层 — 仅 3 个法定域

```
macwiki/            ← 编译产物根目录
├── ai/             ← AI 技术（模型/Agent/工程/工具链/基础设施）
├── finance/        ← 金融投资（市场/个股/行业/交易经验）
└── reading/        ← 阅读笔记（读书/评论/产品评测）
```

根目录只允许以上 3 个法定域 + `.git/` + `.obsidian/` + `hot.md` + `index.md` + `gbrain.yml`。其他任何目录/文件属非法，由自愈脚本 day 1 告警。

### 2.2 finance 板块（15）

| 目录名（中） | 对应 macraw 源 | 内容边界 |
|---|---|---|
| `AI算力/` | `macraw/finance/ai-computing/` | AI/芯片/算力/光通信/半导体/HBM/CPO 等概念题材 Wiki |
| `个股分析/` | `macraw/finance/stock-analysis/`, `xueqiu/` | 个股基本面/逻辑/深度分析。含子目录：港股/北交所/美股和其他/台湾股 |
| `交易规则/` | — | 融资融券/ST/高股息/并购重组等规则 |
| `周期行业/` | — | 化工/钢铁/水泥/有色/航运等板块 |
| `宏观研究/` | `macraw/finance/macro-analysis/` | 宏观策略/经济数据/券商宏观研报 |
| `政策/` | `macraw/finance/policy/` | 国企改革/碳中和/乡村振兴/产业政策 |
| `散户情绪/` | `macraw/finance/retail-sentiment/` | 每日散户情绪汇总（小红书/雪球热门动态） |
| `新能源/` | `macraw/finance/new-energy/` | 光伏/电池/储能/风电/新能源汽车 |
| `方法论/` | `macraw/finance/methodology/` | 交易方法论/评分体系/分析框架 |
| `每日信息汇总/` | `macraw/finance/daily-info/`, `zsxq/` | 当日信息流（市场/行业/政策/宏观）。cron 独占，禁止其他写入 |
| `每日简报/` | — | 每日简报版 |
| `消费医药/` | `macraw/finance/consumer-healthcare/` | 医药/CRO/消费/白酒/食品/电商/旅游 |
| `金融地产/` | — | 金融/支付/数字资产/地产/物业 |
| `高端制造/` | — | 机器人/军工/航天/航空/传感器 |
| `archive/` | — | 归档区（非内容板块）：每日信息汇总/散户情绪超过 15 天保留窗口的 compiled 页面按 `archive/{YYYY年M月}/{来源board}/{原文件名}` 归档于此，永久保留不删除 |

### 2.3 ai 板块（11 个）

`AI技术与模型/` `Agent与自动化系统/` `AI工程与工具链/` `记忆系统/` `AI产品与应用/` `AI基础设施/` `治理安全与评测/` `Agent运行经验/` `AI热点与信息/` `自动进化/` `工作流程/`

### 2.4 reading 板块（7 个）

`个人成长/` `人文历史/` `商业管理/` `投资理财/` `科技前沿/` `跨分类随机/` `archive/`

### 2.5 index.md 同步规则

- `macwiki/<domain>/index.md` 是板块声明的**唯一权威源**
- `config/wiki_classification.yaml` 的 `domain_categories` 必须与 index.md **严格一致**
- 新增/删除板块：先改 index.md → 同步到 yaml → 再创建/删除 compiled 目录
- 自愈脚本 Step 1 会检查两者一致性，不一致自动修正

---

## 三、文件名命名规则

详见 `references/wiki-filename-conventions-v3.md`。此处只列出速查：

### 3.1 严格格式目录（FILENAME_RULES）

| 目录 | 格式 | 示例 |
|---|---|---|
| 每日信息汇总 | `YYYY-MM-DD[_X].md` | `2026-07-07.md`, `2026-07-03_A.md` |
| 每日简报 | `YYYY-MM-DD.md` | `2026-07-07.md` |
| 散户情绪 | `YYYY-MM-DD.md` 或 `wechat-inbound-*.md` | `2026-07-07.md` |
| 自动进化 | `YYYY-MM-DD.md` | `2026-07-07.md` |
| 个股分析港股 | `{5位}.HK-{名称}.md` | `00700.HK-腾讯控股.md` |
| 个股分析北交所 | `{6位}.BJ-{名称}.md` | `920018.BJ-宏远股份.md` |
| 个股分析美股 | `{代码}.US-{名称}.md` | `NVDA.US-英伟达.md` |
| 个股分析台湾股 | `{代码}.TW-{名称}.md` | — |
| reading 各目录 | `reading-{来源}-{书名}-YYYY-MM-DD.md` | `reading-douban-思考快与慢-2026-07-01.md` |
| 投资理财例外 | 同上 + `中金-{主题}-YYYY-MM-DD.md` | `中金-A股策略展望-2026-07-01.md` |

### 3.2 宽松格式目录（LAX_DIRS — 只禁非法字符）

`AI算力` `交易规则` `周期行业` `宏观研究` `政策` `新能源` `方法论` `消费医药` `金融地产` `高端制造` `AI技术与模型` `Agent与自动化系统` `AI工程与工具链` `记忆系统` `AI产品与应用` `AI基础设施` `治理安全与评测` `Agent运行经验` `AI热点与信息` `工作流程` `archive`

### 3.3 通用禁令（所有文件）

- 禁止非法字符：`<>:"/\|?*` + ASCII 控制字符 0x00-0x1f
- 禁止以 `.` 开头（隐藏文件）
- 禁止首尾空格
- 保留文件名：`index.md` `log.md` `hot.md` `README.md` 不检查

---

## 四、compiled 页面 frontmatter 模板

### 4.1 通用模板（所有 compiled 页面必填字段）

```yaml
---
type: compiled         # 枚举：raw | compiled | analysis | concept | stock_wiki
domain: finance        # 枚举：finance | ai | reading（禁止自造值）
category: AI算力       # 必须是对应 domain 的白名单值
status: published      # 枚举：published | draft | archive
date: YYYY-MM-DD       # 内容日期，非编译日期
confidence: medium     # 枚举：high | medium | low
provenance:
  workflow: content-to-wiki  # 或 auto-heal / wiki_manager 等
  compiled_at: YYYY-MM-DD
tags: [标签1, 标签2]   # 至少一个分类标签
---
```

### 4.2 category 白名单（domain=finance）

`AI算力` `个股分析` `交易规则` `周期行业` `宏观研究` `政策` `散户情绪` `新能源` `方法论` `每日信息汇总` `每日简报` `消费医药` `金融地产` `高端制造` `archive`

### 4.3 category 白名单（domain=ai）

`AI技术与模型` `Agent与自动化系统` `AI工程与工具链` `记忆系统` `AI产品与应用` `AI基础设施` `治理安全与评测` `Agent运行经验` `AI热点与信息` `自动进化` `工作流程`

### 4.4 category 白名单（domain=reading）

`个人成长` `人文历史` `商业管理` `投资理财` `科技前沿` `跨分类随机` `archive`

### 4.5 macraw 子目录 → category 映射（domain=finance）

```
ai-computing/      → AI算力
daily-digest/      → 每日信息汇总
stock/             → 个股分析
stock-analysis/    → 个股分析
macro-analysis/    → 宏观研究
policy/            → 政策
market-hotspots/   → 方法论（或对应行业板块）
methodology/       → 方法论
new-energy/        → 新能源
retail-sentiment/  → 散户情绪
zsxq/              → 每日信息汇总
xueqiu/            → 个股分析
```

### 4.6 status 映射表

| 原值 | 目标 | 说明 |
|---|---|---|
| `published` / `verified` / `active` / `compiled` | `published` | 已发布 |
| `archived` / `superseded` / `stale` | `archive` | 已归档 |
| `raw` / `unprocessed` / `needs_review` / `draft` / `待分析` / `已定根因` | `draft` | 草稿/待处理 |
| MISSING | `draft` | 默认 |

---

## 五、每日信息汇总自愈规则

### 5.1 禁止进入的模板污染

由 `daily_info_compile.py` 的 `_filter_forbidden_sections()` 和 `_FORBIDDEN_SECTION_PREFIXES` 约束：

```
## 板块归类
## 摘要
## 关键信息
## 来源锚点
## 免责声明
## 风险提示
## 法律声明
## 小作文/段子群总结
## Manual Notes
## 当日编译记录
```

### 5.2 体积门禁

- 软限制：50KB，硬限制：60KB（`--max-page-bytes 60000`）
- 超限时按一级章节 `## X` 边界自动拆分，两片各自完整
- 分片命名：`{date}.md` → `{date}_A.md`、`{date}_B.md`（`_pt2`、`_pt3` 格式兼容）

### 5.3 写入者约束（P0 规则）

- **content-to-wiki 禁止 `put_page` 到 `finance/每日信息汇总/{date}`** — 该页面由 cron `daily_info_compile.py` 独占维护，其他任何写入者（包括手动入库）不得直接写入
- 如需反映入库内容到每日信息汇总，由 cron compile pipeline 侧处理
- 违反后果：覆盖编译记录，需从 gbrain 版本历史回滚恢复

---

## 六、编译路由核心知识

### 6.1 `_resolve_category` 优先链（核心路由逻辑）

编译管线将 raw 文件映射到 compiled 分类的核心函数，**前序命中会短路后续步骤**：

1. CLI `--category` 参数 → 直接归一化返回
2. frontmatter `category` 字段 → 归一化后返回（或 pending）
3. `source_category_map` 显式映射 → **强映射，命中即返回**（绕过内容分类）
4. `category_aliases` 别名解析
5. `infer_category`（基于正文关键词的兜底分类）
6. `FINANCE_PENDING_CATEGORY` → 不落盘、不报错

**关键规则**：`source_category_map` 是强映射，命中后直接返回，**不会调用 `infer_category()`** 做基于内容的关键词匹配。这意味着 raw 文件的内容（个股代码、行业关键词）完全不影响分类决策。

### 6.2 编译侧 + 采集侧双路由

- **编译侧**（`_resolve_category()` in `normalizers.py`）：决定 raw → compiled 的分类
- **采集侧**（`postcrawl_refine.py` 的 `ROUTING_MATRIX`）：决定爬虫产物写入哪个 raw 目录
- **两者可能冲突**：采集侧将 zsxq 兜底路由到 `每日信息汇总/` raw 目录后，编译侧即使移除了知识星球映射，仍可能因 `每日信息汇总: "每日信息汇总"` 映射将文件强映射回每日信息汇总
- 排障时**必须同时检查两处**，不能只看一边

### 6.3 实战经验（2026-07-05）

`知识星球 → 每日信息汇总` 的 `source_category_map` 映射导致 159/172（92.4%）文件被错误路由。修复方案：移除该映射，让文件走 frontmatter category → LLM 分类路由链。诊断方法：`_finance_raw_parent_category` 返回非空字符串且目标不是概念板块时 → 强映射生效。

### 6.4 多目标编译规则（2026-07-07）

**核心原则：一条 raw 信息可能同时编译到多个 wiki 目标**，不是一对一映射。

典型场景（设计原则摘要，完整方案见下方链接）：
| raw 内容类型 | 编译目标 1 | 编译目标 2 | 说明 |
|---|---|---|---|
| 券商看好高测股份的碳化硅业务 | `finance/个股分析/688556.SH-高测股份.md` | `finance/AI算力/碳化硅.md` | 既进个股 wiki，也进概念 wiki |
| 九丰能源商业航天特气新订单 | `finance/个股分析/605090.SH-九丰能源.md` | `finance/高端制造/商业航天.md` | 个股+行业双线 |
| 某个消费医药板块政策利好 | `finance/消费医药/医药政策.md` | `finance/政策/产业政策.md` | 行业+政策双线 |

📐 **实施架构方案**（2026-07-07 朱雀产出）：`~/.hermes/plans/multi-target-compile-architecture.md`

**方案概要**（路线 A — 三阶段 LLM 驱动）：
1. **阶段1 — 实体识别**：1× LLM 调用分析 raw 全文，输出最多 5 个实体（stock/concept/sector/policy）
2. **阶段2 — 派发去重**：查幂等表（`content_hash` + `target_path`），过滤已编译的目标
3. **阶段3 — 逐目标编译**：对每个目标独立执行"读→融合→写回"（复用现有编译核心）

**关键约束**（方案中确立）：
- 新增 `multi_target.py` 模块 + `prompts/stages/multi_target_route.md` prompt
- 修改 `batch.py`/`compiler.py` 的 `_process_raw_file()` 在现有路由前插入多目标分支
- 默认 `multi_target_enabled=False`，先 shadow 模式收集 3-5 天数据验证准确率
- 幂等跟踪使用独立 `state/compile_idempotency.json`（不侵入现有 compiled frontmatter）
- max_targets=3，confidence gate，allow-list 验证
- 增量成本约 +11 元/天（日均 ~100 条触发多目标）

> 方案已完成架构设计，待主公决策后派青龙/白虎执行。

### 6.5 质量门禁：评分前置（2026-07-07）

**核心原则：不是所有 raw 信息都值得多目标编译。** 先评分再决策：

| 质量等级 | 判断依据 | 编译方式 |
|---|---|---|
| **高价值** | 有明确个股代码+概念关联+机构背书/数据支撑 | LLM 实体识别→N 目标编译融合 |
| **中等** | 主题明确但无直接个股关联 | 按原有单目标编译（不走多目标） |
| **低质量/快讯** | 情绪/传闻/泛泛资讯/无具体信息量 | 直接机械追加或跳过 |

**评分维度**（嵌入 `resolve_multi_targets()` 入口处）：
1. **信息密度**：是否有具体数字、代码、时间、机构名称
2. **个股关联度**：是否提及持仓/重点跟踪个股
3. **概念覆盖度**：是否提供了概念板块的新知识
4. **时效价值**：是否包含新信息而非过期重复

评分结果影响实体识别的 `confidence` threshold：
- 高价值 → threshold=0.5（宽松，更多目标）
- 中等 → threshold=0.7（仅明显目标）
- 低质量 → 不走多目标路径（直接 fallback 到单目标编译）

> 评分是效率优化，不是安全门禁。单目标编译不受影响。

---

## 七、自愈 cron 时间线

| 时间 | 名称 | job_id | 做什么 |
|---|---|---|---|
| 09:00 | macwiki 自愈-早间 | `b401d9e448e6` | `wiki_self_heal.py --mode=full` — 全量自愈 |
| 21:00 | macwiki 自愈-晚间 | `c1d21faa467a` | `wiki_self_heal.py --mode=incremental` — 当日增量 |

### 7.1 自愈 Step 1 — 目录合规

- 检查：子目录 vs index.md 声明的板块
- 修复：多余目录→告警；缺少目录→创建
- 体现铁律 ③（不覆盖）

### 7.2 自愈 Step 2 — 分类对齐

- 检查：frontmatter `category` vs 所在目录名
- 修复：读全文→改 category 字段→写回
- 只修 macwiki，不动 macraw（铁律 ①）
- 先读再改（铁律 ②），每文件只改一次（铁律 ③）

### 7.3 自愈 Step 3 — 文件名合规

- 三维度检查：全局非法字符→严格格式匹配→宽松跳过
- 只告警不 rename（改名风险高，断引用）
- 规则来源：`references/wiki-filename-conventions-v3.md`

### 7.4 自愈 Step 4 — 每日信息汇总污染修复

- 复用 `daily_info_compile.py` 的 `_filter_forbidden_sections()` + `split_large_page()`
- 先读全文识别模板 vs 数据（铁律 ②），融合后写回（铁律 ③）

---

## 八、常用排查命令

```bash
# 检查目录合规
python3 scripts/cron/wiki_self_heal.py --mode=full

# 仅检查（不修复）
python3 scripts/cron/wiki_self_heal.py --mode=full --dry-run

# 检查每日信息汇总污染
grep -c '板块归类' macwiki/finance/每日信息汇总/*.md

# 检查 category 与目录名一致性（frontmatter category vs 父目录名）
# 用 wiki_self_heal.py step 2 的判定逻辑跑一遍（只读报告，不修文件）
cd ~/.hermes && python3 scripts/cron/wiki_self_heal.py --mode=full 2>&1 | grep classification

# 查看巡检报告
cat logs/wiki_health/self_heal_$(date +%Y-%m-%d)_full.json

# 手动触发一遍编译 (已验证 forbidden filter)
python3 -m skills.rainevo.wiki_manager.scripts compile daily --date $(date +%Y-%m-%d --date=yesterday)
```

---

## 九、相关文件索引

| 内容 | 位置 |
|---|---|
| 自愈脚本 | `scripts/cron/wiki_self_heal.py` |
| 命名规则详情 | `references/wiki-filename-conventions-v3.md` |
| 编译管线架构 | `wiki-content-management/SKILL.md` |
| 多目标编译架构方案 | `~/.hermes/plans/multi-target-compile-architecture.md` |
| 内容入库流程 | `content-to-wiki/SKILL.md` |
| 分类映射配置 | `config/wiki_classification.yaml` |
| 每日信息汇总编译 | `wiki_manager/daily_info_compile.py` |
| 编译 prompts | `prompts/{domain}/{category}.md` |
| 巡检报告 | `logs/wiki_health/` |
| cron 定义 | `cron/jobs.json` |
