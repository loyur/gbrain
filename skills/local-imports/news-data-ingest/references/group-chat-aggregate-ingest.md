# 群聊汇总类公众号文章入库 — 27B 抽不全 / 错配名 案例库

## 场景识别

"叙事平权" / "盘后半小时" / "群聊精华" / "游资复盘" 等公众号每日推送的"25个炒股群围观记录""XX 个群聊汇总"类文章：

- **特点**：单篇文章罗列 50–150 个 A 股标的（灵魂标的 + 群友热议 + 错杀/补涨），是当日资金面 + 题材热点的密集快照
- **价值**：下游 sentiment 模块、消费侧 tag 检索都依赖其 `stock_codes` / `stock_names` 完整性
- **陷阱**：与 OCR sidebar 污染不同，**正文本身是干净的**，问题出在 27B 对密集标的的处理能力上限——既抽不全，又会错配相似名字

## 真实案例：2026-06-22 叙事平权《25个炒股群围观记录 0622》

**msg_id**：`ps:25b5cb26d22b28a61d635ced92cca27b`
**URL**：https://mp.weixin.qq.com/s/W6cfdFxCx_SF0tSNm9rYAA

### 失败模式 #1：27B 抽不全

| 项 | 值 |
|---|---|
| 原文标的数 | ~90 个（含大金融/半导体设备/光通信/液冷/端侧推理/涨价周期/反思映射 7 大板块） |
| 27B 抽出 | 8 个 `stock_codes` |
| `parse_stock_codes(head)`（标题+前500字符）抽出 | 10 个（与 27B 部分重叠） |
| 合并去重后 | 17 个 |

27B 倾向只挑"灵魂标的"（板块龙头），大量"群友热议"段里的中小盘被丢掉。这不是 bug，是这类长文 + 多板块场景下 27B 的能力上限。

### 失败模式 #2：错配名（更严重）

`build_stock_json_from_codes` 内部按 `ts_code → name` 反查股票名时，对相近代码返回了"同名近似但不同标的"的股票名：

| 文中提到 | 入库错的 `stock_codes` | 入库错的 `stock_names` | 真实应配 |
|---|---|---|---|
| 新华保险（灵魂标的） | `600587.SH` | `新华医疗` | `601336.SH` |
| 东方财富（灵魂标的） | `600278.SH` | `东方创业` | `300059.SZ` |
| 中际旭创（群友热议） | `605305.SH` | `中际联合` | `300308.SZ` |
| 华泰（券商合并） | `600308.SH` | `华泰股份` | `601688.SH` |
| 招商证券（券商） | `600036.SH` | `招商银行` | `600999.SH` |
| 中信 | `601318.SH` | `中国平安` | `601066.SH` |
| 兴业银行 | `601166.SH` | `兴业银行` | 文中未明确提，27B 自加 |
| 金鸿顺 | `603922.SH` | `金鸿顺` | 文中未提 |
| 龙芯中科 | `688047.SH` | `龙芯中科` | 文中未提 |

错配的 9 个里有 6 个是"主体名带'X'，库里检索到前缀相同的另一支股票"；其余 3 个是 27B 自加。

### 失败模式 #3：27B 摘要本身正确

27B summary 完全对得上原文主旨——"市场呈现极致分化，大金融板块受资金追捧，科技主线遭挤压。核心逻辑聚焦半导体国产替代、AI算力基础设施及大金融护盘，成交量创历史新高。" — **问题只在 stock_codes / stock_names 两个字段**。

## 识别信号（任一即视为该类入库异常）

1. `stock_names` 含 `content` 全文搜不到的名字（高发）
2. `stock_names` 含"X 医疗 / X 创业 / X 联合 / X 股份 / 中国平安 / 招商银行 / 兴业银行 / 金鸿顺 / 龙芯中科"等"通用名"（疑似错配）
3. `stock_codes` 出现 `6xxxxx.SH` 系列跨界（金融板块不该出现制造业代码，或反之）
4. `array_length(stock_codes, 1)` 在 5–20 之间且与正文标的密度（>50）严重不匹配 → 抽不全
5. 27B summary 准确但 stock_codes 跑偏 → 大概率错配

```sql
-- 快速筛查近 N 天错配嫌疑记录
SELECT msg_id, title, stock_codes, stock_names,
       array_length(stock_codes,1) AS n
FROM news_data
WHERE source = 'wechat_post'
  AND pub_date > NOW() - INTERVAL '14 days'
  AND (
    '新华医疗' = ANY(stock_names)
    OR '东方创业' = ANY(stock_names)
    OR '中际联合' = ANY(stock_names)
    OR '华泰股份' = ANY(stock_names)
    OR '招商银行' = ANY(stock_names)
    OR '中国平安' = ANY(stock_names)
    OR '金鸿顺' = ANY(stock_names)
    OR '龙芯中科' = ANY(stock_names)
  )
ORDER BY pub_date DESC;
```

## 修复方法

### 方法 A（推荐）：用 `manual_stock_codes` 重跑 ingest

按文章板块人工 curate 8–15 个核心标的（灵魂标的 + 群友热议高频），传入 `manual_stock_codes`：

```python
result = ingest_one(
    url="https://mp.weixin.qq.com/s/W6cfdFxCx_SF0tSNm9rYAA",
    title="25个炒股群围观记录 0622",
    content=content,
    pub_date="2026-06-22",
    author="叙事平权",
    source_label="wechat_post",
    category="wechat_post",
    source_prefix="ps",
    manual_stock_codes=[
        # 大金融（灵魂标的）
        "601336.SH",  # 新华保险
        "300059.SZ",  # 东方财富
        "601628.SH",  # 中国人寿
        "601211.SH",  # 国泰海通
        # 半导体设备 / 国产替代
        "688146.SH",  # 中船特气
        "300085.SZ",  # 银之杰
        # AI 算力 / 光通信
        "300308.SZ",  # 中际旭创
        "600522.SH",  # 中天科技
    ],
)
```

**关键点**：`manual_stock_codes` 接受的是 `ts_code` 全量形式（带 `.SZ`/`.SH`），内部走 `normalize_ts_code` + dedup；只覆盖 stock_codes/stock_names，**不重跑 27B**（summary/sentiment/score 保留）。

### 方法 B：入库后 SQL 修正（更快，不重跑 27B）

`manual_stock_codes` 路径下的 `stocks` JSON 字段用的是 `ts_code` key 而不是 `code`，写 SQL 时要注意：

```sql
WITH keep AS (
    SELECT unnest(ARRAY[
        '300085.SZ','688146.SH','601336.SH','601211.SH',
        '601628.SH','300308.SZ','300059.SZ','600522.SH'
    ]) AS ts_code
)
UPDATE news_data n
SET stock_codes = (SELECT array_agg(ts_code) FROM keep),
    stock_names = (
        SELECT array_agg(name)
        FROM keep k JOIN stocks_local s ON s.ts_code = k.ts_code
    ),
    stocks = (
        SELECT jsonb_agg(jsonb_build_object('ts_code', ts_code, 'name', name))
        FROM keep k JOIN stocks_local s ON s.ts_code = k.ts_code
    ),
    updated_at = NOW()
FROM (SELECT * FROM keep) k  -- 需要 FROM 触发 lateral
WHERE n.msg_id = 'ps:25b5cb26d22b28a61d635ced92cca27b';
```

**更简洁的 Python 脚本**（推荐，已验证可行）：

```python
import json, psycopg
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.core.stock_identity import (
    normalize_ts_code, build_stock_json_from_codes,
)

mid = "ps:25b5cb26d22b28a61d635ced92cca27b"
keep_raw = ["300085.SZ","688146.SH","601336.SH","601211.SH",
            "601628.SH","300308.SZ","300059.SZ","600522.SH"]
keep, seen = [], set()
for c in keep_raw:
    n = normalize_ts_code(c)
    if n and n not in seen:
        seen.add(n); keep.append(n)

stocks = build_stock_json_from_codes(keep)  # 返回 [{"ts_code":..., "name":...}]
names = [s["name"] for s in stocks]

with psycopg.connect(get_db_url(), autocommit=True) as c, c.cursor() as r:
    r.execute("""UPDATE news_data
                  SET stock_codes=%s::text[], stock_names=%s::text[],
                      stocks=%s::jsonb, updated_at=NOW()
                  WHERE msg_id=%s""",
              (keep, names, json.dumps(stocks, ensure_ascii=False), mid))
    print(f"affected = {r.rowcount}")
```

## 预防：入库前 curate 一次核心标的

群聊汇总类文章入库前，**必须**人工扫一遍"板块灵魂标的"+"群友热议高频"段，把每个名字搜一下确认 ts_code（这个动作 30 秒内能完成，比事后修 SQL 快得多）：

```python
# 防呆：核对库里的 ts_code → name 反查结果是否一致
def verify_codes(raw_codes: list[str]) -> list[dict]:
    out = []
    for c in raw_codes:
        n = normalize_ts_code(c)
        if not n:
            print(f"  ⚠️  drop invalid: {c}")
            continue
        info = build_stock_json_from_codes([n])
        if info and info[0].get("name"):
            out.append({"ts_code": n, "name": info[0]["name"]})
        else:
            print(f"  ⚠️  no name for {n}")
    return out
```

**判定红线**：
- 文章里说"新华保险"，库里反查必须返回 `新华保险`（601336.SH），不能是 `新华医疗`（600587.SH）
- 文章里说"东方财富"，库里反查必须返回 `东方财富`（300059.SZ），不能是 `东方创业`（600278.SH）
- 不一致就 **drop 该 code**，宁可少抽不错配

## 与 OCR sidebar 污染的边界

| 维度 | OCR sidebar 污染（见 ocr-sidebar-pollution.md） | 群聊汇总错配（本文） |
|---|---|---|
| 触发源 | OCR 输出的 PDF 扫描件，含"相关推荐"侧栏 | 微信公众号文章正文（已切分干净） |
| 失败位置 | `parse_stock_codes` + 27B 都被 sidebar 误导 | 27B 抽不全 + `build_stock_json_from_codes` 错配 |
| 修复策略 | 入口前 `strip_sidebar` + `manual_stock_codes` | 入口前人工 curate `manual_stock_codes` + 库内 name 反查校验 |
| `summary` 是否污染 | 通常正常 | **完全正常**，27B 摘要能力 OK，问题只在 stock_codes |

**关键差异**：OCR sidebar 错配的名字通常在原文搜不到（来自侧栏）；群聊汇总错配的名字在原文搜得到（主体正确，代码被错配）。用这个反查 SQL 一步区分：

```sql
-- 文章里出现 vs 入库错配 对照
SELECT msg_id, n.title, n.stock_names,
       EXISTS(SELECT 1 FROM unnest(n.stock_names) sn
              WHERE n.content ILIKE '%' || sn || '%') AS any_match
FROM news_data n
WHERE msg_id = 'ps:25b5cb26d22b28a61d635ced92cca27b';
-- any_match=true 且 stock_names 含陌生名 → 群聊汇总错配（本文 case）
-- any_match=false → OCR sidebar 污染（见 ocr-sidebar-pollution.md）
```

## 同类来源清单（都建议走 manual_stock_codes 强制）

| 来源 | 公众号矩阵 | 入库 category | 风险等级 |
|---|---|---|---|
| 叙事平权 | 25 个炒股群围观记录系列 | `wechat_post` | 🔴 高（标的密度 >50，27B 必然错配） |
| 盘后半小时 | A 股盘后资金流向 / 题材复盘 | `wechat_post` | 🟡 中（标的密度 20–40） |
| 群聊精华 | XX 群每日精华 | `wechat_post` | 🟡 中 |
| 游资复盘 | 龙虎榜 + 游资动向 | `wechat_post` | 🟢 低（标的密度 <20） |

🔴 必走 manual_stock_codes；🟡 建议走；🟢 可选。