# 概念题材 Wiki 页创建工作流

> 创建：2026-06-24 | 基于同花顺 407 个概念题材的批量创建实践

## 数据源

**同花顺概念题材** — 通过 tushare `ths_index(type='N')` 获取，共约 407 个活跃概念（不含季度预增类）。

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

映射逻辑见 `/tmp/relocate_concepts.py`。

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
