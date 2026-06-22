# OCR Sidebar 污染 — 案例库

## 什么是 sidebar 污染

从网页（雪球 / 微信 / 调研纪要发布页 / 财经门户）抓取或 OCR 的 content，**几乎一定会带上右侧"相关推荐""热门内容""在看"侧栏**。侧栏里的每一条都有自己的标题、股票代码、作者、阅读量；它们会被原样写进 `content`，下游 `parse_stock_codes` + 27B 预处理都会把侧栏里的代码/股票名抽出来。

侧栏在原 content 里长这样（雪球截图 OCR 典型）：

```
1 相关推荐
高测股份NDR: EMRE…  【公司NDR】高测股份 (688556 CH) 202632...
半导体设备供应链调研: 26 年订单需求增长前景, …
半导体设备厂调研: 清洗/电…
纪要                  2B)
```

正文（要保留的）和侧栏（要去掉的）混杂，OCR 引擎不做语义切分。

## 真实案例：2026-06-22 高测 NDR（msg_id `ps:2456b2842af4ebd75d4d19f2acc58883`）

**任务**：入库 OCR 后的高测股份 NDR 调研纪要，主体是高测股份 (688310.SH)。

**踩坑**：源文件 `/tmp/gaoce_full.txt`（16259 字节，8079 字符）包含雪球页面侧栏，里面有另一篇 "高测股份NDR:EMRE" 文章的片段，文字带 `(688556 CH) 202632...`；另外侧栏标题 "波多排在数据中心应用分析" 和 "光芯片龙头调研" 的某些词被 `parse_stock_codes` 误识为"上海家化"（600315.SH）。

**污染结果**：

```sql
SELECT stock_codes, stock_names FROM news_data WHERE msg_id = 'ps:2456b2842af4ebd75d4d19f2acc58883';
-- stock_codes      : {600315.SH, 688556.SH}
-- stock_names      : {上海家化, 高测股份}
-- 真实期望          : {688310.SH} → {高测股份}
```

**27B summary 本身正确**（"高测股份光伏主业维稳…"），问题只在 `stock_codes/stock_names` 两个字段被 sidebar 污染。

## 识别信号（任一即视为污染）

1. `stock_names` 出现 `content` 全文搜不到的名字
2. `stock_codes` 数量 > 1 且其中含不同板块（一个 6xx 一个 0xx/3xx 跨界）
3. `stock_codes` 出现文中未出现过的代码（人工对照 OCR 原文确认）
4. 27B summary 正确但 stock_codes 明显跑偏 → 大概率 sidebar

## 修复方法

### 方法 A（推荐）：用 `manual_stock_codes` 重跑 ingest

修改 `/tmp/gaoce_ingest.py`（或你这次的脚本）：

```python
result = ingest_one(
    url="local://doc_86592bcc791d",
    title="高测股份 NDR 一主业维稳、泛半导体业务及北美客户进展",
    content=content,
    pub_date="2026-06-17",
    author="本营签约分析师",
    source_label="本营NDR",
    category="调研纪要",
    source_prefix="ps",
    manual_stock_codes=["688310.SH"],   # ← 新增
)
```

模板已支持（见 SKILL.md 的 `ingest_one` 签名）。重跑后：

- `stock_codes` = `{688310.SH}`
- `stock_names` = `{高测股份}`
- 27B summary / sentiment / score 不变（`manual_stock_codes` 只覆盖 stock_codes，不重跑 27B）

### 方法 B：入库后 SQL 修正

如果不想重跑：

```sql
-- 1) 修 stock_codes / stock_names
UPDATE news_data
SET stock_codes = ARRAY['688310.SH'],
    stock_names = ARRAY['高测股份'],
    updated_at = NOW()
WHERE msg_id = 'ps:2456b2842af4ebd75d4d19f2acc58883';

-- 2) 同步修 extended_fields->'llm_preprocess'->'stock_codes'（jsonb）
UPDATE news_data
SET extended_fields = jsonb_set(
        extended_fields,
        '{llm_preprocess,stock_codes}',
        '["688310.SH"]'::jsonb,
        false
    ),
    updated_at = NOW()
WHERE msg_id = 'ps:2456b2842af4ebd75d4d19f2acc58883';
```

⚠️ **不要用 `extended_fields = '{...}'::jsonb` 整体覆盖**——会丢掉其他字段（author、ingest_source、llm_preprocess 里的 summary/sentiment 等）。用 `jsonb_set` 定点改。

⚠️ 还要同步改 `extended_fields->'stocks'` 里的 `name` 字段（如果 27B 输出过股票名），否则下游按 stocks.name 取会有矛盾：

```sql
UPDATE news_data
SET extended_fields = jsonb_set(
        extended_fields,
        '{stocks}',
        '[{"code":"688310.SH","name":"高测股份"}]'::jsonb,
        false
    )
WHERE msg_id = 'ps:2456b2842af4ebd75d4d19f2acc58883';
```

## 预防：入库前 sidebar 剥离

在 `preprocess_news_item` 之前对 `content` 做一次 sidebar 截断：

```python
SIDEBAR_MARKERS = [
    "\n1 相关推荐", "\n1 热门内容", "\n1 同行在看",
    "\n[报名中]\n", "下载APP", "用户50520932",
    "本公司签约分析师",  # 雪球右下角分析师卡片
]

def strip_sidebar(text: str) -> str:
    cut = len(text)
    for m in SIDEBAR_MARKERS:
        idx = text.find(m)
        if idx > 0 and idx < cut:
            cut = idx
    return text[:cut].rstrip()
```

对雪球来源几乎能裁掉 30%~50% 垃圾字符，OCR 质量越差效果越明显。

## 同类来源清单（都是高污染风险）

| 来源 | 侧栏位置 | 典型标记 |
|---|---|---|
| 雪球文章页 | 右栏 + 底部"相关推荐""热门" | `1 相关推荐`、`1 热门内容`、`用户<id>` |
| 微信公众号 | 几乎无（已做切分） | — |
| 本营/进门财经 | 顶部"发布人"卡片 | `本公司签约分析师`、`郑重声明` |
| 财联社/华尔街见闻 | 右栏快讯流 | `热门`、`最新` |
| 调研纪要 PDF | 几乎无（已做版面切分） | — |

**OCR 进来的内容默认按"雪球/本营"对待，先 strip 再 ingest**。
