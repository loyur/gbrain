# stock_name 错配（非 OCR 来源）— 案例库

## 什么是"非 OCR 来源错配"

`build_stock_json_from_codes(codes)` 内部走两步：
1. `normalize_ts_code(code)` 拿 ts_code（**这一步通常正确**）
2. 在 stock_basic 表里按 ts_code fuzzy match 查股票名（**这一步可能错配**）

错配的根因：stock_basic 表里同一前缀 / 相邻代码有多只股票（尤其是新近更名/借壳/重组的代码），fuzzy 匹配命中了"不对"的那只。
**与 OCR sidebar 污染不同**：原文 content 干净、27B summary 正确，只有 `stock_codes` ↔ `stock_names` 这一对映射错位。

## 真实案例：2026-06-22 公众号"25个炒股群围观记录 0622"（msg_id `ps:25b5cb26d22b28a61d635ced92cca27b`）

**任务**：入库微信公众号正文 1351 字节，原文明确写"新华保险 / 东方财富 / 中际旭创 / 华泰"（券商合并后）/ "中国人寿"。

**踩坑**：入库后 `stock_names` 出现 9 个原 content 搜不到的名字：

| ts_code | 错配的名字 | 原文真实名字 |
|---|---|---|
| 600587.SH | 新华医疗 | 新华保险 (601336.SH) |
| 600278.SH | 东方创业 | 东方财富 (300059.SZ) |
| 605305.SH | 中际联合 | 中际旭创 (300308.SZ) |
| 600308.SH | 华泰股份 | 华泰（券商合并后）/ 601688.SH 华泰证券 |
| 601318.SH | 中国平安 | （文中未提中国平安） |
| 600036.SH | 招商银行 | 招商证券 (600999.SH) |
| 601166.SH | 兴业银行 | （文中未提兴业银行） |
| 603922.SH | 金鸿顺 | （文中未提） |
| 688047.SH | 龙芯中科 | （文中未提） |

**根因**：`build_stock_json_from_codes` 把 normalize 后的 ts_code 配对错了 stock_basic 表里的 name（fuzzy 命中了同前缀/相邻代码的另一只股票）。

**27B summary 正确**（"市场呈现极致分化，大金融板块受资金追捧…"）—— 这条线索是关键识别信号：如果 27B summary / sentiment 正确但 stock_names 跑偏，**问题不在 27B，在 stock_basic 模糊匹配**。

## 识别信号

1. **27B summary 正确 + stock_names 跑偏** → 大概率本案例
2. `stock_names` 出现原 content 全文搜不到的名字（人工对照 content 全文确认）
3. `stock_codes` 中含 600xxx / 300xxx / 688xxx 混搭，且与文中提到的板块不符
4. 重新跑 27B 后问题依旧 → 确认错配不在 27B
5. **与 OCR sidebar 区分**：本文 content 来源是干净网页（无 OCR、无 sidebar），如果是 OCR 源 + sidebar，先看 `references/ocr-sidebar-pollution.md`

## 修复方法（入库后 SQL 修正，不重跑 27B）

保留正确的、删除错配的 ts_code，然后用 `normalize_ts_code + build_stock_json_from_codes` 重构 stocks 字段（确保 ts_code ↔ name 一致）：

```python
import json
import psycopg
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.core.stock_identity import (
    normalize_ts_code, build_stock_json_from_codes,
)

mid = "ps:25b5cb26d22b28a61d635ced92cca27b"
# 人工对照原文 curate 出来的正确代码清单
keep_raw = ["300085.SZ", "688146.SH", "601336.SH", "601211.SH",
            "601628.SH", "300308.SZ", "300059.SZ", "600522.SH"]

keep, seen = [], set()
for c in keep_raw:
    n = normalize_ts_code(c)
    if n and n not in seen:
        seen.add(n); keep.append(n)

stocks = build_stock_json_from_codes(keep)
names = [s["name"] for s in stocks]
# ↑ 注意 key 是 ts_code 不是 code（见 SKILL.md pitfall #8）

with psycopg.connect(get_db_url(), autocommit=True) as c, c.cursor() as r:
    r.execute("""UPDATE news_data
                  SET stock_codes = %s::text[],
                      stock_names = %s::text[],
                      stocks = %s::jsonb,
                      updated_at = NOW()
                  WHERE msg_id = %s""",
              (keep, names, json.dumps(stocks, ensure_ascii=False), mid))
```

⚠️ **必须用 `normalize_ts_code` 重新走一遍**——手动填的 `"300085.SZ"` 可能因大小写/空格/前缀问题插入失败。

⚠️ **必须重新生成 `stocks` jsonb**——只改 `stock_codes` + `stock_names` 不改 `stocks` 时，下游按 `stocks.name` 取会拿到旧的错配名字。

⚠️ **如果要保留更多股票**，人工对照原文补全 keep_raw 即可（本文原文有 90+ 个股票名，但 27B 没全抽出来，补全到 keep_raw 里就能落库更多）。

## 修复方法（重跑 ingest 入口：manual_stock_codes）

如果还没入库、或愿意重跑，在 `ingest_one(...)` 调用时显式传 `manual_stock_codes`：

```python
result = ingest_one(
    url="https://mp.weixin.qq.com/s/...",
    title="25个炒股群围观记录 0622",
    content=content,
    pub_date="2026-06-22",
    author="叙事平权",
    source_label="wechat_post",
    category="wechat_post",
    source_prefix="ps",
    manual_stock_codes=[
        "300085.SZ", "688146.SH", "601336.SH", "601211.SH",
        "601628.SH", "300308.SZ", "300059.SZ", "600522.SH",
        # ...人工对照原文补全
    ],
)
```

`manual_stock_codes` 只覆盖 `stock_codes/stock_names/stocks`，**不**重跑 27B（summary / sentiment / score / keywords 都保留）。

## 预防（不完美的方案）

- **入库后必做一次 `stock_names ↔ content` 关键词校验**：把 `stock_names` 里每个名字在 content 里 search，全部命中才算合格；任何一个搜不到就要进人工/SQL 修正流程。
- **27B 抽 stock_codes 时附 confidence**：当前 27B prompt 不带 confidence，无法在 ingest 阶段自动判断是否需要补 manual_stock_codes。
- **修复 stock_basic 表里的 alias 错配**（工程改进，非 ingest 阶段职责）：定位到 fuzzy 匹配里命中错只股票的代码，在 stock_basic 表里给 ts_code 加 alias 强制映射。

## 同类来源清单（高错配风险）

| 来源 | 错配概率 | 备注 |
|---|---|---|
| 微信公众号正文 | 中 | 本文就是案例；公众号正文通常干净，但 27B 抽的代码有限 |
| 雪球用户文章页 | 高 | OCR sidebar + name 错配两个问题叠加，先看 ocr-sidebar-pollution.md |
| 调研纪要 PDF | 低 | stock_basic 映射通常正确，主要风险在 OCR |
| 财联社 / 华尔街见闻 | 中 | 文章 body 干净，但侧栏快讯流可能被 web_extract 一并抓进 content |
| 知识星球 / 韭研公社 | 中 | 正文是聊天流，股票名错配 + OCR 都有 |

## 验证 SQL（精查某条记录）

```sql
-- 1) stock_names 里每个名字在 content 里是否能搜到
WITH names AS (
    SELECT unnest(stock_names) AS name FROM news_data WHERE msg_id = 'ps:YOUR_MSG_ID'
)
SELECT n.name, position(n.name IN news_data.content) > 0 AS found
FROM names n, news_data WHERE news_data.msg_id = 'ps:YOUR_MSG_ID';

-- 2) 如果有搜不到的，列出该记录供人工 curate
SELECT msg_id, title, stock_codes, stock_names, LENGTH(content) AS len
FROM news_data
WHERE msg_id = 'ps:YOUR_MSG_ID'
  AND EXISTS (
      SELECT 1 FROM unnest(stock_names) AS n
      WHERE position(n IN content) = 0
  );
```

如果第 2 条 SQL 返回非空 → 踩了本案例的坑，按上面的 SQL 修正流程走。