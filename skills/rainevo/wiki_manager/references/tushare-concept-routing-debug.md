# Tushare 概念路由：板块→Wiki Category 翻译层

## 背景

编译流水线将 macraw raw 文件路由到 macwiki compiled 分类时，有三条概念路由路径（详见 `references/concept-page-workflow.md`）：

| 路径 | 来源 | 函数 |
|------|------|------|
| **路径A** | 正文提取股票代码 → tushare 反向映射 → 板块 | `_tushare_concept_route()` |
| **路径B** | 正文匹配 ≥5 字概念名 → tushare 映射 → 板块 | `_tushare_concept_text_match()` |
| **路径C** | 关键词匹配 / 目录强映射 → wiki category | `_finance_concept_candidate()` 关键词分支 |

**问题**：路径A 和 路径B 直接返回 tushare sector 名（如 "数字经济"），而 allow-list gate `_assert_category_allowed()` 只接受 `domain_categories` 中的分类名（如 "AI算力"）。两者不匹配时抛出：

```
compiled 目录 [数字经济] 不在 finance 域 allow-list
```

## 根因

`tushare_concept_sector_map.yaml` 中的 sector（板块）名与 `wiki_classification.yaml` 的 `domain_categories` 分类名不一致：

| tushare sector | wiki category | 原因 |
|----------------|---------------|------|
| 数字经济 | AI算力 | 数字经济的底层技术（区块链、云计算、数字孪生、物联网等）在 wiki 分类体系中归入 AI算力 |
| 宏观研究 | 宏观研究 | 同名，无问题 |
| 新能源 | 新能源 | 同名，无问题 |

tushare sector → wiki category 的映射已经在 `wiki_classification.yaml` 的 `finance.concept_map.tushare` 中有定义（形如 `数字经济: {category: AI算力, concept: 数字经济}`），但路径A/路径B **未经过这个映射**，直接返回了原始 tushare sector 名。

## 修复

**文件**: `normalizers.py`

### 新增函数

1. **`_load_tushare_sector_to_wiki_category()`** — 从 `concept_map.tushare` + `concept_wikis` 构建 sector→wiki_category 映射表。兜底策略：
   - 从 `concept_map.tushare` 的每一条 `{概念名: {category, concept}}` 提取 `category`
   - 聚合 tushare sector 下所有概念的 category 投票，取最高频者
   - 硬编码覆盖表（`_SECTOR_OVERRIDES`）解决 signature 映射缺失的 case

2. **`_tushare_sector_to_wiki_category(sector)`** — 翻译函数，三级 fallthrough：
   - 如果 sector 本身已在 `domain_categories` allow-list → 直接通过
   - 否则查 `_load_tushare_sector_to_wiki_category()` 映射表
   - 仍未命中 → 返回原值（后续由 allow-list gate 拒绝）

### 修改函数

3. **`_tushare_concept_route()`** — 返回前将 `best_sector` 通过 `_tushare_sector_to_wiki_category()` 翻译

4. **`_tushare_concept_text_match()`** — 返回前将 `sector` 通过 `_tushare_sector_to_wiki_category()` 翻译

## 已知未处理

| 场景 | 影响 | 状态 |
|------|------|------|
| 新 tushare sector 加入但未在 concept_map.tushare 中映射 | allow-list gate 阻止，日志中有 `sector=XXX → wiki_category=XXX` 行 | 需人工添加映射 |
| concept_wikis 中概念映射变化 | `_load_tushare_sector_to_wiki_category()` 会在下次调用时自动重算 | 自动适应 |
| tushare 新增分类（如"低空经济"作为独立 sector） | 如果新 sector 名已在 domain_categories 中，直接通过；否则需添加映射 | 需人工更新 |

## 排查指南

当出现 `compiled 目录 [XXX] 不在 finance 域 allow-list` 错误时：

```bash
# 1. 确认 tushare sector → wiki category 映射
python3 -c "
from skills.rainevo.wiki_manager.normalizers import _load_tushare_sector_to_wiki_category
mapping = _load_tushare_sector_to_wiki_category()
for sector, cat in sorted(mapping.items()):
    print(f'{sector:20s} → {cat}')
"

# 2. 检查 sector 是否在 domain_categories allow-list 内
python3 -c "
from skills.rainevo.wiki_manager.classification import get_classification_rules
rules = get_classification_rules()
cats = rules.domain_categories('finance')
print('Finance categories:', cats)
print()

# 查 XXX
sector = 'XXX'  # 替换为报错的 sector
print(f'{sector} in categories: {sector in cats}')
"

# 3. 如果不在，检查 concept_map.tushare 中是否有映射
python3 -c "
from skills.rainevo.wiki_manager.classification import get_classification_rules
rules = get_classification_rules()
tushare_map = rules.finance_concept_map().get('tushare', {})
# 搜索包含 XXX 的概念
for concept, mapping in tushare_map.items():
    if 'XXX' in concept or 'XXX' in str(mapping.get('category','')):
        print(f'{concept} → {mapping}')
"
```

## 修复涉及的代码点

```
normalizers.py:
  ├── _TUSHARE_SECTOR_TO_WIKI_CATEGORY (缓存变量)       ← 新增
  ├── _load_tushare_sector_to_wiki_category()            ← 新增
  ├── _tushare_sector_to_wiki_category()                 ← 新增
  ├── _tushare_concept_route()                           ← patch
  └── _tushare_concept_text_match()                      ← patch
```
