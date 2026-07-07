# 跨文件实体列表架构设计（2026-07-07 审计）

## 背景

wiki_manager 的实体列表分散在多个文件。2026-07-07 审计了所有列表的用途、重叠关系，结论是**各列表用途独立、无实质重叠、不应合并**。

本文档记录各列表的设计意图和边界，防止未来被错误合并或重复创建。

## 实体列表总览

| 列表 | 文件 | 行号 | 条目数 | 用途 | 变动频率 |
|------|------|------|--------|------|----------|
| `_TRACKED_ENTITIES` | `multi_target.py` | 65-89 | ~22 | 持仓/重点跟踪个股名 → 质量评分中的 stock association | 随持仓变化，中等 |
| `_QUALITY_CONCEPT_KEYWORDS` | `multi_target.py` | 92-158 | ~67 | 关键概念/政策关键词 → 质量评分中的 concept coverage | 随市场主题变化，中低 |
| `_AMBIGUOUS_STOCK_NAMES` | `stock_merge.py` | 195 | 8 | 名称太泛不能用于名匹配 → stock merge 去重 | 几乎不变 |
| `_GENERIC_WORDS` | `normalizers.py` | 151-155 | ~6 | tushare 概念名排除列表（涨停等泛词）→ 路径B匹配过滤 | 几乎不变 |
| `_TUSHARE_SECTOR_MAP` | `normalizers.py` | 18 | hundreds | 动态加载 `tushare_concept_sector_map.yaml`，缓存 | 数据源变化时 |
| `_TUSHARE_SECTOR_TO_WIKI_CATEGORY` | `normalizers.py` | 26 | hundreds | 从 `wiki_classification.yaml` concept_map 构建的反向映射 | yaml 变化时 |
| `wiki_classification.yaml concept_map.tushare` | config YAML | 680+ | ~200 | tushare 概念→wiki分类路由的权威源 | 中低 |
| `wiki_classification.yaml category_rules.finance` | config YAML | 282+ | ~150 | finance 域关键词→分类映射 | 低 |

## 重叠分析（详细）

### `_QUALITY_CONCEPT_KEYWORDS` vs `category_rules.finance`（YAML）

**表面重叠**：「碳化硅」「CPO」「低空经济」等出现在两处。

**实质不重叠**：
- `_QUALITY_CONCEPT_KEYWORDS` = **手工精选的~67个核心概念**，专门用于质量评分中计算 concept_score（每命中 +0.4，上限 2.0）。条目必须少而精——命中率高的热门概念才有意义。
- `category_rules.finance` = **全量分类匹配规则**（~150个关键词），用于将 raw 文件路由到正确的 compiled 分类。追求覆盖广度。

**若合并**：把 67 个精选词换成 150+ 个全量词会导致 concept_score 膨胀（大量泛词命中），质量门禁失效。

### `_QUALITY_CONCEPT_KEYWORDS` vs `concept_map.tushare`（YAML）

**表面重叠**：「液冷」「光伏」「机器人」「半导体」「芯片」「储能」同时出现。

**实质不重叠**：
- YAML 条目是 **tushare 概念路由**——告诉系统「tushare 的 '液冷服务器' 概念路由到 wiki 的 'AI算力/液冷'」。概念名与分类名不一定相同。
- `_QUALITY_CONCEPT_KEYWORDS` 是**质量评分概念词**——在正文中命中就加分。词本身不需要与任何路由逻辑一致。

**若合并**：路由映射（YAML）与评分词集（_QUALITY_CONCEPT_KEYWORDS）是正交的两种数据结构，合并到一处会破坏各自的专用性。YAML 需要 {concept_name → {category, concept}} 结构，评分需要简单的 set[str]。

### `_TRACKED_ENTITIES` vs 其他列表

**零重叠**——这是持仓个股名（「高测股份」「九丰能源」等），不是概念/分类/泛词。跟其他任何列表都没有关键词交集。

### `_AMBIGUOUS_STOCK_NAMES` vs 其他列表

**零重叠**——这些是 8 个中文泛词（「机器人」「中国卫星」「卫星」「软件」「科技」「电子」「信息」「能源」），用于 stock_merge.py 的名称匹配过滤。跟其他列表的用途和条目都不同。

### `_TUSHARE_SECTOR_TO_WIKI_CATEGORY` vs YAML 的 concept_map

**衍生关系（非重叠）**：前者是后者的运行时反向缓存。代码中的 `_load_tushare_sector_to_wiki_category()` 实时从 YAML 的 `concept_map.tushare` 构建反向映射（concept→sector→wiki_category），使用 LRU 模式（全局变量缓存，模块级 reload 时清空）。这是缓存层，不是重复数据。

## 方法论：评估跨文件实体合并的 5 问

当 future agent 面对类似的「多处实体列表」问题，按以下顺序评估：

### 第 1 问：用途相同吗？
两个列表是否用于**同一个计算步骤**？（得分？匹配？路由？过滤？）
- 同一步骤 → 需要检查是否重复
- 不同步骤 → 不合并，即使关键词有重叠

### 第 2 问：数据结构相同吗？
两个列表是否能用**同一容器类型和访问模式**？
- YAML 需要 `{key → {category, concept}}` 对象结构，评分只需要 `set[str]` → 不兼容
- `_load_tushare_sector_to_wiki_category()` 需要 `dict[str, str]` 映射，与 set 不兼容

### 第 3 问：变动频率和驱动源一致吗？
- 评分词集随市场热度变化（手工调整）
- 路由映射随 tushare 分类变化（数据源驱动）
- 持仓列表随主公买卖变化（业务驱动）
- 泛词排除表几乎不变（设计固定）
→ 不同驱动源、不同频率的列表不应该绑在一起

### 第 4 问：改一处会牵连另一处的使用者吗？
- 如果把 `_TRACKED_ENTITIES` 搬出 `multi_target.py`，`_quality_score()` 必须跨文件 import → 增加耦合
- 合并时优先考虑**原地不动**，除非有实质的维护便利

### 第 5 问：合并后文件间的 import 图会恶化吗？
- 将 X 的列表搬到 Y 文件 → Y 会被 X 的使用者 import（或反向）
- 如果合并导致 X→Y→Z 的循环依赖，**放弃合并**
- 如果合并后列表文件被 5+ 个模块 import 而当前只需 1 个模块访问，**放弃合并**

## 检查清单（合并前必问）

- [ ] 两个列表用途完全相同？
- [ ] 数据结构兼容？
- [ ] 变动频率相同？
- [ ] 驱动源相同？
- [ ] 不使用相同关键词的上下文不同？
- [ ] 合并后 import 图不会恶化（不产生循环依赖、不增加 2+ 个 import 调用者）？
- [ ] 合并不会使某个模块需要加载不需要的数据（冷启动问题）？
- [ ] 关键词重叠是真正的数据冗余，还是「同一个词在不同语境有不同语义」？

**所有 8 项都通过 → 可以合并。否则保持分离，每处注释说明用途边界。**
