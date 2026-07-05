# 概念题材 Wiki 页创建工作流

> 创建：2026-06-24 | 基于同花顺 407 个概念题材的批量创建实践
> 更新：2026-07-05 | 补充概念管道架构 + 自动建壳模式 + concept_wikis 迁移方法

## 概念管道架构（2026-07-05 补充）

编译管线中的概念路由由三层配置 + 三条路径协同工作。理解这个架构是进行概念相关改动的先决条件。

### 三层 YAML 配置

| 配置段 | 文件 | 用途 | 概念数 |
|--------|------|------|--------|
| `finance.concept_wikis` | `config/wiki_classification.yaml` | 本地 Wiki 概念白名单 — 定义哪些概念有 compiled 页面、归哪个 category | ~35 → ~260（迁移后） |
| `finance.concept_map` | `config/wiki_classification.yaml` | 外部概念名→本地概念的映射表（含 tushare 别名和 aliases 兜底） | ~30 映射条目 |
| `tushare_concept_sector_map.yaml` | `config/tushare_concept_sector_map.yaml` | tushare 概念分类（板块级），供 Path A 股票代码→板块路由使用 | 227 个分类（含排除 26） |

### 三条概念路由路径

`normalizers.py` 中 `_finance_concept_candidate()` 执行以下三条概念路由路径：

**路径A（优先）：股票代码 → tushare 反向映射**
1. 从正文提取股票代码（`\d{6}\.(SZ|SH)`）
2. 查 `_load_tushare_stock_concept_map()`（`state/rainevo/tushare_stock_concept_map.json`，由 `sync_stock_themes.py` 生成）
3. 代码→概念名→板块映射，取票数最高的板块
4. 数据源：`tushare_concept_sector_map.yaml` 的 `classifications`
5. 不依赖 `concept_wikis`，独立判定

**路径B（次优先）：正文概念名子串匹配**
1. 加载 ≥5 字非泛词概念名列表（`_load_tushare_long_concepts()`）
2. 在 `title + body[:800]` 中查找子串匹配
3. 返回 `(category, concept_name)`
4. 排除泛词：昨日涨停、今日涨停、连续涨停、涨停板、ST板块、*ST、风险警示、昨曾涨停、曾涨停

**路径C（兜底）：关键词匹配**
1. 遍历 `finance.concept_wikis` 中的每个 category 下的概念
2. 用 `strong_haystack`（文件名+标题）和 `weak_haystack`（正文前 1600 字符）做关键词评分
3. 取最高分匹配的 `(category, concept)`
4. 依赖 `concept_wikis` 白名单——不在列表中的概念不会被选中

### 管道中的概念文件落盘

`compiler.py` 中 `_process_raw_file()` 调用 `_finance_concept_candidate()`，在 `concept_targets` 中生成概念目标：

```python
concept_path = target_root / concept_category / f"{concept_subcategory}.md"
concept_item = {
    "raw": str(raw_path),
    "category": concept_category,
    "subcategory": concept_subcategory,
    "target_path": str(concept_path),
    "compiled": str(concept_path),
    "mode": "concept_link" if stock_code else "extract_concept",
    "kind": "concept",
}
```

概念文件路径为 `finance/<category>/<concept_subcategory>.md`（扁平化，无二级目录）。
不创建独立 `概念题材/` 目录，按 content 归入已有 compiled 分类。

### 校验门禁

- `_assert_category_allowed()` — concept category 必须在 `domain_categories` allow-list 内
- 叠加闸门（`compiler.py:1394-1400`）：`concept_category` 不在 allow-list → 拒绝生成 concept_target
- `compiled` 路径禁止二级子目录（`_compiled_target_dir` 的硬检验）

## concept_wikis 迁移方法

当需要把 tushare 概念扩展到 `concept_wikis` 时，按以下步骤操作。

### 数据源

`config/tushare_concept_sector_map.yaml` 是权威源（227 个分类概念），由 cron `sync_stock_themes.sh` 维护更新。

### 板块映射

| tushare_sector_map 板块 | finance category | 说明 |
|---|---|---|
| AI算力 | AI算力 | 直接映射 |
| 周期行业 | 周期行业 | 直接映射 |
| 新能源 | 新能源 | 直接映射 |
| 消费医药 | 消费医药 | 直接映射 |
| 金融地产 | 金融地产 | 直接映射 |
| 高端制造 | 高端制造 | 直接映射 |
| 数字经济 | AI算力 | 数字经济概念偏 AI 底层和科技 |
| 排除 | 不加入 | 26 个排除概念不进入任何 category |

### 合并规则

1. **去重**：现有 `concept_wikis` 已包含的概念不重复添加
2. **保留现有映射**：同一概念名在现有 `concept_wikis` 中有不同的 category 分类时，保持现有分类不动
3. **长概念名保留原名**：如「东数西算(算力)」「虚拟数字人」直接作为概念条目名
4. **同步补充 concept_map**：对新加入的概念，补充 `finance.concept_map.tushare` 和 `finance.concept_map.aliases` 映射

### 验证

```bash
# 各 category 概念数分布
python3 -c "
from skills.rainevo.wiki_manager.classification import get_classification_rules
rules = get_classification_rules()
subcategories = rules.finance_subcategories()
for cat, concepts in sorted(subcategories.items()):
    print(f'{cat}: {len(concepts)} concepts')
"
# 总计应接近 tushare 分类数（227 - 排除26 + 保持原有）
```

## 自动建壳模式（Pipeline Modification Pattern）

当编译管线路由命中概念目标但目标 .md 不存在时，自动创建 skeleton 页面的模式。

### 触发时机

**不在 plan 阶段创建**（compiler.py 生成 `concept_targets` 时），只在实际写入阶段创建。

```python
# 推荐位置：batch.py 处理 plan 时，或 stock_merge.py 落盘前
if (
    config.domain == "finance"
    and "mode" in target_item
    and target_item.get("mode") in ("concept_link", "extract_concept")
    and target_item.get("kind") == "concept"
    and not Path(target_item["compiled"]).exists()
):
    _create_concept_skeleton(target_item)
```

### Skeleton 格式

```markdown
---
title: {概念名}
type: concept
domain: finance
category: {category}
created: {YYYY-MM-DD}
tags:
  - 概念题材
  - concept
---

# {概念名}

> 自动创建的概念页面。后续 macraw 有对应 raw 源文档时，编译管线会自动更新此页面。
```

### 约束

1. **不覆盖**：目标文件已存在 → 跳过
2. **通过 allow-list 校验**：concept category 必须在 `domain_categories` 内
3. **只限 finance 域**：ai/reading 域不触发概念自动建壳
4. **dry-run 不创建**：只在实际写入阶段触发
5. **文件名含特殊字符替换**：`/` `\` `:` `*` `?` `"` `<` `>` `|` → `_`
6. **骨架只含 frontmatter 和一行注释**：不填充成分股数据
7. **不要回溯修复历史**：只对后续编译路由命中时生效

## 分类放置规则

概念页**不**放在单独的"概念题材"目录，而是按内容分类映射到 finance 已有 compiled 目录：

| 目标目录 | 典型概念 |
|----------|----------|
| AI算力/ | 人工智能、AIGC、DeepSeek、英伟达概念、先进封装、CPO、液冷服务器、存储芯片 |
| 新能源/ | 固态电池、光伏、HJT/TOPCON/BC电池、储能、风电、充电桩、无人驾驶 |
| 消费医药/ | CRO、创新药、减肥药、医美、白酒、预制菜、消费电子、小米概念、抖音概念 |
| 高端制造/ | 人形机器人、减速器、商业航天、低空经济、飞行汽车、军工、卫星导航 |
| 金融地产/ | 互联网金融、数字货币、数据要素、跨境支付(CIPS)、物业管理 |
| 周期行业/ | 稀土永磁、磷化工、黄金、煤炭、航运、一带一路、粤港澳大湾区 |
| 政策/ | 国企改革、碳中和、乡村振兴、新型城镇化、专精特新 |
| 交易规则/ | 融资融券、沪/深股通、ST板块、高股息精选、股权转让 |

## 创建流程

### 1. 获取概念列表
```bash
cd ~/.hermes/skills/SupremeFormless && source .env && \
~/.hermes/skills/SupremeFormless/venv/bin/python3 -c "
import tushare as ts, json, os
with open(os.path.expanduser('~/.hermes/.env')) as f:
    for l in f:
        if l.startswith('TUSHARE_TOKEN'):
            ts.set_token(l.split('=')[1].strip()); break
df = ts.pro_api().ths_index(type='N')
df = df[~df['ts_code'].str.startswith('8833')]  # 排除宽基指数
concepts = [{'code': r['ts_code'], 'name': r['name'], 'count': int(float(r['count']))} for _, r in df.iterrows()]
with open('/tmp/tushare_concepts.json', 'w') as f:
    json.dump(concepts, f, ensure_ascii=False, indent=2)
print(f'{len(concepts)} concepts saved')
"
```

### 2. 批量创建基础页
生成带 frontmatter（`type: concept`）的基础页面，成分股数据可选后续 enrich：
```python
body = f"""---
title: {name}
type: concept
domain: finance
category: {target_dir}  # 映射到的目标目录
stock_count: {cnt}
concept_code: {code}
created: {today}
tags:
  - 概念题材
  - {name}
---
# {name}
...
"""
```

### 3. Enrich 核心概念
对经常查询的概念，用 tushare `ths_member(ts_code=code)` 获取成分股列表并写入 `related_stocks`。

### 4. Frontmatter 标准字段
- `type: concept`
- `domain: finance`
- `category: {目标目录名}`
- `related_stocks: [代码列表]` — 最新 20 只核心成分股

## Prompt 覆盖层

`prompts/finance/概念题材.md` 已创建，包含概念页编译规范。后续 raw 源文件进入 macraw 后，compile 管线会按正常流程编译更新。
