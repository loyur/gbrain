---
name: news-data-ingest
description: 当需要把外部抓取到的少量/单条 A 股财经/股票相关内容（雪球、微信公众号、研报、调研纪要、新闻稿等）手工入库到 SupremeFormless `news_data` 表时使用。覆盖单条 INSERT/UPSERT、27B 预处理（llm_preprocess）、股票代码归一、sentiment/score 落库、与已有记录的合并。**不是**批量爬虫调度（那个走 `crawlers/run_all.sh`），是手工 ad-hoc 写入场景。
requires:
  - "table:news_data"
  - "service:postgresql"
  - "service:ollama:18085"
  - "env:SF_DB_URL"
  - "module:psycopg"
  - "skill:news-data-refine"
ensures:
  - "data:news_data-record"
  - "database:news_data"
  - "state:llm-preprocessed"
---

# 手工入库单条新闻到 `news_data`

抓爬虫只覆盖主路径。少量 ad-hoc 内容（用户发一个雪球 URL / 微信链接 / 某条调研纪要）走手工入库脚本，直接 INSERT `news_data`，必须配套 27B 预处理否则下游无法消费。

## 关键 Pitfall（2026-06-16 主公纠正后沉淀）

1. **`preprocess_news_item(item, source_name=...)` 是原地修改 `item.extra`**，不是返回新值。INSERT 时必须用 `item.extra`，**不能**用调用前自己构造的 extra 字典——这是最常见的"我跑了预处理但库里没字段"bug。代码模板如下：

   ```python
   item = NewsItem(..., extra={"author": "...", ...})
   preprocess_news_item(item, source_name="xueqiu_post")
   # ↓ 必须用 item.extra，不能用上面构造的那个 dict
   cur.execute(..., psycopg.types.json.Jsonb(item.extra), ...)
   ```

2. **默认后端 = `llama` + `qwen27b`**（不是 8B）。`llm_preprocess.py` 模块名沿用旧 8B 命名，但实际跑的是 qwen27b（`SF_CRAWLER_PREPROCESS_LLAMA_MODEL=qwen27b`，server `http://127.0.0.1:18085/v1`）。`llm_preprocess_8b` 字段名保留仅作**向后兼容别名**，新代码用 `llm_preprocess`。

3. **stock_codes 格式归一**：`parse_stock_codes` 返回 `002600` 形式，`build_stock_json_from_codes` 内部加 `.SZ` 后缀。手动 dedup 必须先 `normalize_ts_code()`，否则 `002600` 和 `002600.SZ` 会被视为不同 key，导致 `stock_names` 出现重复。

4. **失败不阻断入库**：27B 服务挂/超时/解析失败只 log warning，不抛异常。INSERT 照常，但 `llm_preprocess` 字段为 NULL。下游消费前应查 `extended_fields->>'llm_preprocess' IS NULL` 决定补跑策略。

5. **msg_id 生成**：必须是稳定可复算的哈希（建议 `prefix + sha256(source|url|title[:120])[:32]`），保证 ON CONFLICT upsert 幂等。雪球/微信等不同来源用不同前缀（如 `xq:` / `ps:`）方便溯源。

6. **stock_names 错配是常见故障，不只 OCR 来源**。两种成因：
   - **OCR sidebar 污染**：调研纪要/雪球 OCR 文本带"相关推荐/热门文章"侧栏，被 `parse_stock_codes` + 27B 一起抽走。识别信号：`stock_names` 出现原 content 没出现过的名字（如"上海家化"），或 `stock_codes` 数量 > 1 且跨板块。
   - **`build_stock_json_from_codes` 名字 lookup 错配**：即使 content 干净（如微信公众号正文），`normalize_ts_code` 拿到正确 ts_code 后，`build_stock_json_from_codes` 在 stock_basic 表里 fuzzy match 时会把同前缀/相邻代码的股票名拿来（典型例子：601336.SH 应该是新华保险，配成了"新华医疗"；300059.SZ 应该是东方财富，配成了"东方创业"）。识别信号：`stock_codes` 长度看似合理，但 `stock_names` 出现 content 里搜不到的板块名/股票名。
   - **修复入口**都是 `manual_stock_codes` 显式覆盖（见模板）或入库后 SQL UPDATE。**不要重跑 27B**——错配不在 27B，而在 stock_basic 模糊匹配环节。详见 `references/ocr-sidebar-pollution.md` 和 `references/stock-name-mismatch.md`。

7. **验证 SQL 的"最近一条"陷阱**。`ORDER BY pub_date DESC LIMIT 1` 在按 `ps:`/`xq:` 这类前缀筛时，如果同一天有多条入库（不同时间戳），返回的会是当天最晚写入的那条，**未必是你刚插入的那条**。永远用 `WHERE msg_id = '<your_msg_id>'` 精查；只在确认库内当天只有你这一条时才用 `LIMIT 1`。

8. **`build_stock_json_from_codes` 返回的 key 是 `ts_code` 不是 `code`**。模板里写 `s["code"]` 会抛 `KeyError`——inspect 阶段打印每条记录时必须用 `s.get("ts_code")`。`stock_names = [s["name"] for s in stocks]` 这行没问题（只用 name），但任何遍历打印/再加工 stocks 列表的代码都用 `ts_code` 取。

## 最小可工作模板

```python
import hashlib, json, os
from datetime import datetime
from pathlib import Path
import psycopg
from psycopg.types.json import Jsonb

WORKSPACE = Path.home() / ".hermes"
os.environ.setdefault("SF_CRAWLER_PREPROCESS_BACKEND", "llama")
os.environ.setdefault("SF_CRAWLER_PREPROCESS_LLAMA_MODEL", "qwen27b")
import sys; sys.path.insert(0, str(WORKSPACE))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.core.stock_identity import (
    build_stock_json_from_codes, normalize_ts_code,
)
from skills.SupremeFormless.core.stock_matcher import parse_stock_codes
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item
from skills.SupremeFormless.data.crawlers.postgres_text import (
    remove_nul_bytes, sanitize_postgres_text,
)


def build_msg_id(source_prefix: str, url: str, title: str) -> str:
    raw = f"{source_prefix}|{url}|{title[:120]}"
    return f"{source_prefix}:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def ingest_one(*, url, title, content, pub_date, author, source_label, category,
               source_prefix="ps", manual_stock_codes=None):
    """
    manual_stock_codes: list[str] | None
        显式指定 stock_codes（覆盖 27B + 解析结果），用于 OCR sidebar 污染场景。
        例：manual_stock_codes=["688310.SH"]
        - 仍会跑 27B 预处理（拿 summary/sentiment），但 stock_codes/stock_names 用本参数覆盖
        - 内部仍走 normalize_ts_code + dedup
    """
    msg_id = build_msg_id(source_prefix, url, title)
    pub_date_dt = pub_date if isinstance(pub_date, datetime) else datetime.fromisoformat(pub_date)

    # 1) parse stock codes from title + first 500 chars
    stock_codes_initial = parse_stock_codes(title + " " + content[:500])

    # 2) build NewsItem
    item = NewsItem(
        msg_id=msg_id, title=title, content=content, pub_date=pub_date_dt,
        source=source_label, category=category, url=url,
        stock_codes=list(stock_codes_initial),
        extra={"author": author},
    )

    # 3) 27B preprocess (in-place mutates item.extra)
    preprocess_news_item(item, source_name=category)

    # 4) merge stock codes:
    #    - manual_stock_codes (highest priority, OCR noise override)
    #    - initial parse + 27B output (normalize, dedup)
    llm_codes = (item.extra.get("llm_preprocess", {}) or {}).get("stock_codes", []) or []
    if manual_stock_codes:
        merged = []
        seen = set()
        for c in manual_stock_codes:
            n = normalize_ts_code(c)
            if n and n not in seen:
                seen.add(n); merged.append(n)
    else:
        merged, seen = [], set()
        for c in (list(stock_codes_initial) + list(llm_codes)):
            n = normalize_ts_code(c)
            if n and n not in seen:
                seen.add(n); merged.append(n)
    stocks = build_stock_json_from_codes(merged)
    stock_names = [s["name"] for s in stocks]
    item.stock_codes = sanitize_postgres_text(merged)
    item.extra["stocks"] = stocks
    item.extra["stock_names"] = stock_names
    item.extra["stock_codes"] = merged
    item.extra = sanitize_postgres_text(item.extra)

    # 5) sentiment / score（优先取 27B 输出）
    llm_pp = item.extra.get("llm_preprocess", {}) or {}
    sentiment = llm_pp.get("sentiment", "neutral")
    score = float(llm_pp["relevance"]) * 20 if llm_pp.get("relevance") else None

    # 6) upsert
    with psycopg.connect(get_db_url(), autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO news_data
                (msg_id, source, title, content, url, pub_date, stocks, stock_codes, stock_names,
                 sentiment, score, created_at, extended_fields, author)
                VALUES (%s,%s,%s::text,%s::text,%s,%s,%s::jsonb,%s::text[],%s::text[],%s,%s,%s,%s,%s)
                ON CONFLICT (msg_id) DO UPDATE SET
                    content = CASE
                        WHEN news_data.content IS NULL OR TRIM(news_data.content)='' THEN EXCLUDED.content
                        WHEN LENGTH(COALESCE(news_data.content,'')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.content
                        ELSE news_data.content END,
                    extended_fields = CASE
                        WHEN news_data.content IS NULL OR TRIM(news_data.content)='' THEN EXCLUDED.extended_fields
                        WHEN LENGTH(COALESCE(news_data.content,'')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.extended_fields
                        ELSE news_data.extended_fields END,
                    stock_codes = CASE
                        WHEN news_data.content IS NULL OR TRIM(news_data.content)='' THEN EXCLUDED.stock_codes
                        WHEN LENGTH(COALESCE(news_data.content,'')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.stock_codes
                        ELSE news_data.stock_codes END,
                    sentiment = COALESCE(EXCLUDED.sentiment, news_data.sentiment),
                    score = COALESCE(EXCLUDED.score, news_data.score),
                    updated_at = CASE
                        WHEN news_data.content IS NULL OR TRIM(news_data.content)='' THEN NOW()
                        WHEN LENGTH(COALESCE(news_data.content,'')) < LENGTH(EXCLUDED.content) THEN NOW()
                        ELSE news_data.updated_at END
                RETURNING (xmax=0)::int AS is_insert""",
                (msg_id, source_label, remove_nul_bytes(title), remove_nul_bytes(content),
                 url, pub_date_dt, json.dumps(stocks, ensure_ascii=False), item.stock_codes,
                 sanitize_postgres_text(stock_names), sentiment, score, datetime.now(),
                 Jsonb(item.extra), remove_nul_bytes(author)),
            )
            is_insert = bool(cur.fetchone()[0])
    return {"msg_id": msg_id, "is_insert": is_insert, "stocks": stock_names,
            "sentiment": sentiment, "score": score,
            "summary": (llm_pp.get("summary") or "")[:80]}
```

## 触发场景

- 用户直接发一个雪球 / 微信公众号 / 调研纪要 URL 并说"爬取并入库"
- 用户要求从发现报告(fxbaogao)搜索/获取研报摘要 → 读 `references/fxbaogao-cli.md` 获取 CLI 用法和入库方案
- 入库后 `stock_names` 出现 content 里没有的股票名（OCR 抓取了"相关推荐"侧栏） → 读 `references/ocr-sidebar-pollution.md` 看修复 SQL + 预防脚本
- 入库群聊汇总类公众号（如"25个炒股群围观记录"），27B 抽不全 + 错配名 → 读 `references/group-chat-aggregate-ingest.md` 看 manual_stock_codes 模板 + 错配修复 SQL
- cron 漏抓但用户手动补一条
- 测试环境灌 demo 数据

## 不适用

- 批量 / 定时抓取 → 走 `crawlers/run_all.sh` + 各爬虫模块
- 修改已有记录的 sentiment / score → 走 SQL UPDATE，不重跑入库
- 写持仓账务 / 评分 / 股票池 → 走对应模块（portfolio / scoring / stock-pool），不要绕道 `news_data`
- **个股深度研报/研究文章/调研纪要**（用户直接分享的文章，不是批量爬虫）→ 走 **macraw + macwiki** 路线：先保存原始稿到 gbrain（macraw），再提炼核心逻辑更新 macwiki。个股类更新对应个股 wiki；行业/产业类新建概念 wiki（如 `AI算力/MLCC.md`）。不走 `news_data` DB 入库。详见 `references/stock-research-to-brain-wiki.md`。
- **通用技术/方法论/知识库架构文章**（非 A 股标的，如 SAG+LLM Wiki、AI 架构、工具评测等）→ 走 **macraw/<domain>/ + macwiki/<domain>/** 路线。流程：**大象**将原文保存到 `macraw/<domain>/`（如技术类 → `macraw/ai/`）→ **玄武**编译核心逻辑到 `macwiki/<domain>/` 对应目录 → 如需分析价值可选派**朱雀**研究评估。不走 `news_data` DB 入库。注意 slug 路径：`macraw/<domain>/slug` 而非 `<domain>/references/slug`（2026-06-30 主公纠正）。详见 `content-to-wiki` skill。
- **市场日报 / TMT日报 / 行业简报**（非 A 股标的，如弹幕组TMT日报、各大行每日市场简报等）→ 走 **`content-to-wiki` skill** 通用流程：`macraw/{标识}-{date}` raw → `finance/每日信息汇总/{date}` compiled。不走 `news_data` DB 入库。
- **群聊汇总 / 盘后复盘 / 情绪观察类公众号**（叙事平权「25个炒股群围观记录」系列、盘后半小时、群聊精华等）→ **走玄武 wiki 化**（派 `xuanwu` profile，目标 `macwiki/finance/compiled/散户情绪/` 编译 insight 页），**不走** `news_data` 入库。理由（2026-06-23 主公纠正）：此类内容知识沉淀价值 > 事实归档价值；5 大板块 ~90 标的群聊精华入库后 `stock_codes` 只能覆盖 8-15 个（27B 抽不全，参考 Pitfall #6 群聊汇总错配），wiki 化提炼情绪 / 分歧 / 机会前瞻 / 灵魂标的才发挥内容价值。玄武有 0520/0602 多次同类范式沉淀（产物形式：1 总览 + N 板块 insight，frontmatter 严格 `provenance.workflow = wiki_manager.compile_batch`）。
  - **散户情绪触发关键词**：标题或正文含「群聊围观记录」「群聊精华」「情绪观察」「散户情绪」「看多」「看空」「分歧」「灵魂标的」→ **默认派玄武散户情绪，不要派青龙入库**
  - **⚠️ 排除条件（来源优先级判定）**（2026-07-05 主公纠正）：以下关键词虽含「盘后」「龙虎榜」但**不属于**散户情绪，需按来源二次判定：
    - **「龙虎榜」**：来源为微信群聊/社交平台（叙事平权等公众号）→ 散户情绪（散户对龙虎榜的情绪反应）；来源为券商数据统计/机构席位分析/官方数据平台 → 走 **每日信息汇总** 或 **个股分析**
    - **「盘后复盘」**：来源为微信群聊/社交平台 → 散户情绪（群聊盘后讨论）；来源为技术面/资金流向分析（含K线、均线、量能、MACD等技术指标）→ 走 **个股分析** 或 **每日信息汇总**
    - **来源优先级规则**：**微信群聊/社交平台/散户自媒体** → 散户情绪倾向；**券商研报/官方公众号/财经媒体/数据统计** → 对应专业分类（个股分析/每日信息汇总/行业分析），不走散户情绪
  - 兜底流程（防大象误判仍走了入库）见 `references/group-chat-aggregate-ingest.md` 内的 `manual_stock_codes` 防呆 + verify_codes 校验 + SQL 修复脚本，但**首选路径已不是入库**。

## 验证

```sql
-- 看 27B 预处理是否落库
SELECT msg_id, title, sentiment, score,
       extended_fields->'llm_preprocess'->>'summary' AS summary,
       stock_names, stock_codes
FROM news_data
WHERE msg_id = 'YOUR_MSG_ID';
```

如果 `summary` 为 NULL 而入库没报错 → 八成是踩了 Pitfall #1（用了错误的 extra 字典）。

如果 `stock_names` 出现原 content 里没有的板块/股票名 → 踩了 Pitfall #6（OCR sidebar 污染），用 `manual_stock_codes` 重跑或见 `references/ocr-sidebar-pollution.md` 的 SQL 修复脚本。

**禁止用 `ORDER BY pub_date DESC LIMIT 1` 当作"刚插入的记录"验证**——同一天可能有多条入库，时间戳更晚的会盖掉你这条。永远精查 msg_id。

## 何时跳过 27B 预处理

- 测试 / 调试不想等 → `SF_CRAWLER_PREPROCESS_ENABLED=0`
- 一次性 demo 数据手动塞 `extended_fields` 也行，但**禁止**在生产链路这么干

## OCR / 扫描件入库的 sidebar 噪声坑

**症状**：当 `content` 来源是 OCR 输出的 PDF 扫描件（如 tesseract 处理图像型 PDF），文本里常含 UI 元素（侧边栏推荐文章、广告、热门内容、评论列表、分享栏）。27B 预处理 `parse_stock_codes` / `extract_summary` 会把这些 sidebar 内容当成正文，识别出"额外"的股票代码或主题，污染主记录。

**实例**（2026-06-22 高测股份 NDR 调研纪要入库）：
- 真实主体：高测股份 (688310.SH)
- 27B 错误识别：`{600315.SH 上海家化, 688556.SH 高测股份}`（688556 来自 sidebar 另一篇推荐文章标题）
- 错误原因：OCR 输出保留了页面右侧栏"热门内容"列表（含 `高测股份 (688556 CH) 202632...` 文本片段）

**预防步骤**（OCR 文本入库前必走）：
1. **OCR 前先裁剪页面**：用 pymupdf 指定 `clip` 矩形只保留正文区域：
   ```python
   pix = page.get_pixmap(dpi=200, clip=pymupdf.Rect(0, 0, page.rect.width, page.rect.height * 0.85))
   ```
2. **OCR 后做 sidebar 清洗**：用关键词（"热门内容"、"下载APP"、"用户登录"、"评论区"、"分享"、"展开"）split content 取前半；或用 27B 自身做一次"主文本提取"prompt
3. **加 manual_stock_codes 覆盖**（推荐）：扩展 `ingest_one` 接受 `manual_stock_codes` 参数，绕过 27B 的 stock_codes 解析，强制写入已知正确代码：
   ```python
   def ingest_one(*, manual_stock_codes=None, **kwargs):
       ...
       if manual_stock_codes:
           merged = [normalize_ts_code(c) for c in manual_stock_codes if normalize_ts_code(c)]
           merged = list(dict.fromkeys(merged))  # dedup, keep order
       ...
   ```

**补救（已入库记录）**：用 SQL 直接覆盖 `stock_codes` / `stock_names`（ad-hoc 修正，不重跑 27B）：
```sql
UPDATE news_data
SET stock_codes = ARRAY['688310.SH'],
    stock_names = ARRAY['高测股份'],
    stocks = '[{"code":"688310.SH","name":"高测股份"}]'::jsonb,
    updated_at = NOW()
WHERE msg_id = 'ps:YOUR_MSG_ID';
```

判断是否需要修正的 SQL：
```sql
SELECT msg_id, title, stock_names, content
FROM news_data
WHERE msg_id = 'ps:YOUR_MSG_ID'
  AND array_length(stock_codes, 1) > 1;
```
