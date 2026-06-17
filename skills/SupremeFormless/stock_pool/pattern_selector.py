#!/usr/bin/env python3
"""
pattern_selector.py — 形态选股模块（每日全量）

存储架构：
  1. public.pattern_stock_pool_current 保留当前最新形态池（按 ts_code UPSERT）
  2. public.pattern_stock_pool_history 保留每日入选历史（按 trade_date + ts_code 幂等追加）
  3. public.stock_pool(pool_type='形态') 保留短期兼容写入，供现有报告继续读取

选股条件：
  1. 放量3倍以上（当日 vol / 前日 vol >= 3）
  2. 或 过去3天有向上跳空缺口且未回补

筛选：取盈亏评分（stock_pnl_score_daily）TOP 10 写入形态股票池。
回望：validate_pattern_pnl() 通过 pattern_retrospect 只读输出收益统计和调参建议。
每日写入：独立 current/history 表记录形态池，兼容层 stock_pool 仍全量替换。

用法:
  python3 skills/SupremeFormless/stock_pool/pattern_selector.py [--date YYYYMMDD] [--dry-run]
"""

from __future__ import annotations

import argparse
import os
import resource
import signal
import sys
import time
import json
from datetime import date, datetime, timedelta
from typing import Optional, Any

import psycopg
import psycopg.rows

# 使用 realpath 解析符号链接，确保路径计算正确
_WS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
if _WS not in sys.path:
    sys.path.insert(0, _WS)

try:
    from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score
except ImportError:
    calc_pnl_score = None


from skills.SupremeFormless.core.settings import get_db_url

DB_DSN = get_db_url()
PATTERN_POOL_SCHEMA = "public"
PATTERN_POOL_CURRENT_TABLE = f"{PATTERN_POOL_SCHEMA}.pattern_stock_pool_current"
PATTERN_POOL_HISTORY_TABLE = f"{PATTERN_POOL_SCHEMA}.pattern_stock_pool_history"
PATTERN_POOL_SOURCE = "pattern_selector"

# 当前形态选股参数；回望模块仅报告建议，不直接改这些参数。
VOL_RATIO_MIN = 3.0
GAP_LOOKBACK_DAYS = 3
TOP_N = 10
PNL_SCORE_MIN: float | None = None


def _stock_summary(candidate: dict[str, Any]) -> dict[str, Any]:
    """返回板块聚类中使用的轻量股票信息。"""
    return {
        "ts_code": candidate.get("ts_code"),
        "symbol": candidate.get("symbol"),
        "name": candidate.get("name"),
        "pnl_score": candidate.get("pnl_score"),
    }


def _industry_rank(industry: str | None, sector_info: dict[str, Any] | None) -> int | None:
    if not industry or not sector_info:
        return None

    industry_cluster = sector_info.get("industry_cluster") or {}
    ranked = sorted(
        industry_cluster.items(),
        key=lambda item: (item[1].get("count", 0), item[1].get("total_pnl", 0.0), item[0]),
        reverse=True,
    )
    for idx, (cluster_industry, _cluster) in enumerate(ranked, start=1):
        if cluster_industry == industry:
            return idx
    return None


def ensure_pattern_pool_tables(conn) -> None:
    """创建形态选股 current/history 表（幂等）。

    SupremeFormless 根配置说明：public 为主公持仓/评分/新闻表，sf 为 AI 实盘账户表。
    形态池属于研究股票池并继续兼容 public.stock_pool，因此新表落在 public schema。
    """
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {PATTERN_POOL_CURRENT_TABLE} (
            ts_code TEXT PRIMARY KEY,
            name TEXT,
            symbol TEXT,
            trade_date DATE NOT NULL,
            rank INTEGER NOT NULL,
            pnl_score NUMERIC(8,2),
            reason TEXT,
            pattern_flags JSONB DEFAULT '{{}}'::jsonb,
            source TEXT DEFAULT '{PATTERN_POOL_SOURCE}',
            active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {PATTERN_POOL_HISTORY_TABLE} (
            trade_date DATE NOT NULL,
            ts_code TEXT NOT NULL,
            name TEXT,
            symbol TEXT,
            rank INTEGER NOT NULL,
            pnl_score NUMERIC(8,2),
            reason TEXT,
            pattern_flags JSONB DEFAULT '{{}}'::jsonb,
            run_id TEXT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            PRIMARY KEY (trade_date, ts_code)
        )
        """
    )
    conn.execute(
        f"""
        ALTER TABLE {PATTERN_POOL_CURRENT_TABLE}
        ADD COLUMN IF NOT EXISTS pattern_flags JSONB DEFAULT '{{}}'::jsonb
        """
    )
    conn.execute(
        f"""
        ALTER TABLE {PATTERN_POOL_HISTORY_TABLE}
        ADD COLUMN IF NOT EXISTS pattern_flags JSONB DEFAULT '{{}}'::jsonb
        """
    )
    conn.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_pattern_stock_pool_current_active_rank
        ON {PATTERN_POOL_CURRENT_TABLE} (active, rank)
        """
    )
    conn.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_pattern_stock_pool_history_trade_rank
        ON {PATTERN_POOL_HISTORY_TABLE} (trade_date, rank)
        """
    )


def enrich_candidates_with_sector(conn, candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """补充候选股行业/概念信息，并计算行业与题材聚类。"""
    ts_codes = list(dict.fromkeys(c.get("ts_code") for c in candidates if c.get("ts_code")))
    if not ts_codes:
        return {
            "industry_map": {},
            "concept_map": {},
            "industry_cluster": {},
            "concept_cluster": {},
        }

    cur = conn.execute(
        """
        SELECT ts_code, industry
        FROM stock_basic
        WHERE ts_code = ANY(%s)
        """,
        (ts_codes,),
    )
    raw_industry_map = {
        row[0]: row[1]
        for row in cur.fetchall()
        if row[0] and row[1]
    }
    industry_map = {ts_code: raw_industry_map.get(ts_code) or "未分类" for ts_code in ts_codes}

    cur = conn.execute(
        """
        SELECT ts_code, ARRAY_AGG(DISTINCT concept_name ORDER BY concept_name) AS concepts
        FROM concept_detail
        WHERE ts_code = ANY(%s)
          AND concept_name IS NOT NULL
          AND concept_name <> ''
        GROUP BY ts_code
        """,
        (ts_codes,),
    )
    concept_map = {
        row[0]: list(row[1] or [])
        for row in cur.fetchall()
        if row[0]
    }

    industry_cluster: dict[str, dict[str, Any]] = {}
    concept_cluster: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        ts_code = candidate.get("ts_code")
        if not ts_code:
            continue

        stock = _stock_summary(candidate)
        industry = industry_map.get(ts_code) or "未分类"
        industry_bucket = industry_cluster.setdefault(
            industry,
            {"count": 0, "total_pnl": 0.0, "stocks": []},
        )
        industry_bucket["count"] += 1
        industry_bucket["total_pnl"] += float(candidate.get("pnl_score") or 0.0)
        industry_bucket["stocks"].append(stock)

        for concept in concept_map.get(ts_code, []):
            concept_bucket = concept_cluster.setdefault(
                concept,
                {"count": 0, "stocks": []},
            )
            concept_bucket["count"] += 1
            concept_bucket["stocks"].append(stock)

    for cluster in industry_cluster.values():
        cluster["total_pnl"] = round(float(cluster["total_pnl"]), 2)

    return {
        "industry_map": industry_map,
        "concept_map": concept_map,
        "industry_cluster": industry_cluster,
        "concept_cluster": concept_cluster,
    }


def build_pattern_flags(
    candidate: dict[str, Any],
    sector_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """将本次命中的形态特征转换为 JSONB 友好的结构。"""
    reason_list = candidate.get("reason_list") or []
    industry = None
    concepts: list[str] = []
    if sector_info:
        ts_code = candidate.get("ts_code")
        industry = (sector_info.get("industry_map") or {}).get(ts_code)
        concepts = (sector_info.get("concept_map") or {}).get(ts_code, [])

    return {
        "volume_breakout": any(str(item).startswith("放量") for item in reason_list),
        "gap_up_not_filled": "向上跳空缺口未回补" in reason_list,
        "reasons": reason_list,
        "industry": industry,
        "concepts": concepts,
        "industry_rank": _industry_rank(industry, sector_info),
    }


def write_pattern_pool(
    conn,
    selected: list[dict[str, Any]],
    trade_date: str,
    run_id: str,
    sector_info: dict[str, Any] | None = None,
) -> None:
    """写入形态池三层存储：current + history + stock_pool 兼容层。"""
    if not selected:
        return

    ensure_pattern_pool_tables(conn)

    # current 表代表当前最新形态池：先整体置 inactive，再按本次结果 UPSERT 为 active。
    conn.execute(
        f"""
        UPDATE {PATTERN_POOL_CURRENT_TABLE}
        SET active = FALSE, updated_at = NOW()
        WHERE active = TRUE
        """
    )

    for rank, c in enumerate(selected, start=1):
        reason = f"盈亏评分{c['pnl_score']:.1f}: {c['reasons']}"
        pattern_flags = build_pattern_flags(c, sector_info)
        conn.execute(
            f"""
            INSERT INTO {PATTERN_POOL_CURRENT_TABLE}
                (ts_code, name, symbol, trade_date, rank, pnl_score, reason,
                 pattern_flags, source, active, updated_at)
            VALUES (%s, %s, %s, %s::date, %s, %s, %s, %s::jsonb, %s, TRUE, NOW())
            ON CONFLICT (ts_code) DO UPDATE SET
                name = EXCLUDED.name,
                symbol = EXCLUDED.symbol,
                trade_date = EXCLUDED.trade_date,
                rank = EXCLUDED.rank,
                pnl_score = EXCLUDED.pnl_score,
                reason = EXCLUDED.reason,
                pattern_flags = EXCLUDED.pattern_flags,
                source = EXCLUDED.source,
                active = TRUE,
                updated_at = NOW()
            """,
            (
                c["ts_code"], c["name"], c["symbol"], trade_date, rank,
                round(float(c["pnl_score"]), 2), reason,
                json.dumps(pattern_flags, ensure_ascii=False), PATTERN_POOL_SOURCE,
            ),
        )
        conn.execute(
            f"""
            INSERT INTO {PATTERN_POOL_HISTORY_TABLE}
                (trade_date, ts_code, name, symbol, rank, pnl_score, reason, pattern_flags, run_id)
            VALUES (%s::date, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
            ON CONFLICT (trade_date, ts_code) DO NOTHING
            """,
            (
                trade_date, c["ts_code"], c["name"], c["symbol"], rank,
                round(float(c["pnl_score"]), 2), reason,
                json.dumps(pattern_flags, ensure_ascii=False), run_id,
            ),
        )

    # 短期兼容层：保留原 stock_pool(pool_type='形态') 全量替换行为，
    # evening_report_fused.py 等下游暂不需要改动。
    conn.execute("DELETE FROM stock_pool WHERE pool_type = '形态'")
    for c in selected:
        conn.execute(
            """INSERT INTO stock_pool
               (pool_type, ts_code, name, symbol, add_date, reason, source, active)
               VALUES (%s, %s, %s, %s, %s::date, %s, %s, true)""",
            (
                "形态", c["ts_code"], c["name"], c["symbol"], trade_date,
                f"盈亏评分{c['pnl_score']:.1f}: {c['reasons']}", PATTERN_POOL_SOURCE,
            ),
        )


def print_sector_summary(
    sector_info: dict[str, Any],
    selected: list[dict[str, Any]],
    logger_fn=print,
) -> None:
    """输出入选股的行业/题材聚类分布。"""
    logger_fn("\n板块/题材分布：")
    if not selected:
        logger_fn("无入选股票")
        return

    industry_cluster = sector_info.get("industry_cluster") or {}
    concept_cluster = sector_info.get("concept_cluster") or {}
    total_selected = len(selected)

    logger_fn("\n行业分布：")
    logger_fn("| 行业 | 入选数 | 占比 | 总盈亏分 | 代表股票 |")
    logger_fn("|------|--------|------|----------|----------|")
    ranked_industries = sorted(
        industry_cluster.items(),
        key=lambda item: (item[1].get("count", 0), item[1].get("total_pnl", 0.0), item[0]),
        reverse=True,
    )
    for industry, cluster in ranked_industries:
        count = int(cluster.get("count") or 0)
        ratio = round(count * 100 / total_selected)
        stock_names = [
            stock.get("name") or stock.get("ts_code")
            for stock in cluster.get("stocks", [])[:3]
        ]
        representative = "、".join(stock_names)
        if len(cluster.get("stocks", [])) > 3:
            representative = f"{representative}、..."
        logger_fn(
            f"| {industry} | {count} | {ratio}% | "
            f"{float(cluster.get('total_pnl') or 0.0):.1f} | {representative} |"
        )

    logger_fn("\n热门题材分布：")
    if not concept_cluster:
        logger_fn("- 无概念标签")
        return
    ranked_concepts = sorted(
        concept_cluster.items(),
        key=lambda item: (item[1].get("count", 0), item[0]),
        reverse=True,
    )
    for concept, cluster in ranked_concepts[:10]:
        logger_fn(f"- {concept}: {int(cluster.get('count') or 0)}只涉及")


def get_trade_date(conn, target_date: date) -> Optional[str]:
    """获取指定日期最近的交易日"""
    ds = target_date.isoformat().replace("-", "")
    cur = conn.execute(
        "SELECT trade_date FROM stock_daily WHERE trade_date <= %s "
        "ORDER BY trade_date DESC LIMIT 1", (ds,),
    )
    row = cur.fetchone()
    return row[0] if row else None


def get_recent_daily(conn, ts_code: str, up_to: str, days: int = 5):
    cur = conn.execute(
        "SELECT trade_date, open, high, low, close, pre_close, vol "
        "FROM stock_daily WHERE ts_code = %s AND trade_date <= %s "
        "ORDER BY trade_date DESC LIMIT %s", (ts_code, up_to, days),
    )
    rows = cur.fetchall()
    rows.reverse()
    return rows


def find_volume_breakout(rows) -> bool:
    if len(rows) < 2:
        return False
    today, yesterday = rows[-1], rows[-2]
    if yesterday[6] is None or yesterday[6] == 0 or today[6] is None:
        return False
    if today[6] / yesterday[6] < VOL_RATIO_MIN:
        return False
    # 放量需收阳线（close > open），下跌不算
    if today[4] is None or today[1] is None or today[4] <= today[1]:
        return False
    return True


def find_gap_up_not_filled(rows) -> bool:
    """过去3天有向上跳空缺口且未回补"""
    if len(rows) < 4:
        return False
    for i in range(max(1, len(rows) - GAP_LOOKBACK_DAYS), len(rows)):
        today, yesterday = rows[i], rows[i - 1]
        if today[3] is not None and yesterday[2] is not None and today[3] > yesterday[2]:
            gap_low = yesterday[2]
            filled = False
            for j in range(i + 1, len(rows)):
                later = rows[j]
                if later[2] is not None and later[2] <= gap_low:
                    filled = True
                    break
                if later[3] is not None and later[3] <= gap_low:
                    filled = True
                    break
            if not filled:
                return True
    return False


def get_stock_name(conn, ts_code: str) -> str:
    cur = conn.execute("SELECT name FROM stock_basic WHERE ts_code = %s", (ts_code,))
    row = cur.fetchone()
    return row[0] if row else ts_code


def get_symbol(conn, ts_code: str) -> str:
    cur = conn.execute("SELECT symbol FROM stock_basic WHERE ts_code = %s", (ts_code,))
    row = cur.fetchone()
    return row[0] if row else ts_code[:6]


def run(target_date: Optional[date] = None, dry_run: bool = False):
    if target_date is None:
        target_date = date.today()

    # 注意：此 handler 对 SIGKILL 无效（SIGKILL 不可捕获）；
    # 仅覆盖"若是 SIGTERM（而非 SIGKILL）"的情境并留痕。
    signal.signal(signal.SIGTERM, lambda *_: (print("[KILLED] by SIGTERM", flush=True), sys.exit(130)))
    _start = time.time()

    conn = psycopg.connect(DB_DSN)
    try:
        trade_date = get_trade_date(conn, target_date)
        if not trade_date:
            print(f"[ERROR] No trade date up to {target_date}")
            return
        td_str = str(trade_date)
        print(f"[INFO] Trade date: {td_str}")

        print(f"[STAGE] scan_start rss={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}KB")

        # 1. 全市场扫描形态
        cur = conn.execute(
            "SELECT ts_code FROM stock_basic "
            "WHERE ts_code LIKE '%.SH' OR ts_code LIKE '%.SZ'" 
        )
        all_stocks = [r[0] for r in cur.fetchall()]
        print(f"[INFO] Scanning {len(all_stocks)} stocks for patterns...")

        candidates = []
        scan_errors = 0
        for idx, ts_code in enumerate(all_stocks):
            if idx % 500 == 0 and idx > 0:
                print(f"[PROGRESS] {idx}/{len(all_stocks)}, candidates={len(candidates)}, errors={scan_errors}")
                time.sleep(0.1)
            try:
                rows = get_recent_daily(conn, ts_code, td_str, 5)
                if len(rows) < 4:
                    continue
                vol_b = find_volume_breakout(rows)
                gap = find_gap_up_not_filled(rows)
                if vol_b or gap:
                    reasons = []
                    if vol_b:
                        ratio = rows[-1][6] / rows[-2][6]
                        reasons.append(f"放量{ratio:.1f}倍")
                    if gap:
                        reasons.append("向上跳空缺口未回补")
                    name = get_stock_name(conn, ts_code)
                    symbol = get_symbol(conn, ts_code)
                    # 过滤 ST 股和北交所股
                    if "ST" in name.upper() or "退" in name:
                        if scan_errors < 5:
                            print(f"[SKIP] ST/退市: {ts_code} {name}", file=sys.stderr)
                        continue
                    candidates.append({
                        "ts_code": ts_code, "symbol": symbol, "name": name,
                        "reasons": "; ".join(reasons), "reason_list": reasons,
                    })
            except Exception as e:
                scan_errors += 1
                print(f"[WARN] Scan candidate skipped: {ts_code}: {e}", file=sys.stderr)

        if scan_errors > 0:
            print(f"[INFO] Scan completed with {scan_errors} errors", file=sys.stderr)

        print(f"[INFO] Pattern candidates: {len(candidates)}, errors: {scan_errors}")

        print(f"[STAGE] score_start n={len(candidates)} rss={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}KB elapsed={time.time() - _start:.1f}s")

        # 2. 全量补算 PnL 评分
        pnl_date = td_str
        cur = conn.execute(
            "SELECT MAX(trade_date) FROM stock_pnl_score_daily "
            "WHERE trade_date <= %s", (td_str,),
        )
        pnl_date = cur.fetchone()[0] or pnl_date

        # 全量刷新 PnL 评分（18:45 早于 20:30 调池，现有评分是昨日的）
        # 每只股票调用 calc_pnl_score 获取今日最新评分
        if candidates:
            print(f"[INFO] Computing fresh PnL scores for {len(candidates)} pattern candidates...")
            computed = 0
            import time as _time
            for idx, c in enumerate(candidates):
                try:
                    t0 = _time.time()
                    score_val, level_val, detail_val = calc_pnl_score(c["ts_code"])
                    if score_val is not None:
                        c["pnl_score"] = float(score_val)
                        try:
                            conn.execute(
                                "INSERT INTO stock_pnl_score_daily "
                                "(ts_code, trade_date, score, level, detail) "
                                "VALUES (%s, %s, %s, %s, %s::jsonb) "
                                "ON CONFLICT (ts_code, trade_date) "
                                "DO UPDATE SET score = EXCLUDED.score, "
                                "level = EXCLUDED.level, detail = EXCLUDED.detail",
                                (c["ts_code"], pnl_date, round(score_val, 1),
                                 level_val or "未知",
                                 json.dumps(detail_val, ensure_ascii=False) if detail_val else "{}"),
                            )
                            conn.commit()
                        except Exception as e:
                            print(f"[WARN] Upsert failed for {c['ts_code']}: {e}", file=sys.stderr)
                            conn.rollback()
                        computed += 1
                    if idx > 0 and idx % 50 == 0:
                        elapsed = _time.time() - t0
                        remaining = (len(candidates) - idx) * elapsed
                        print(f"[PROGRESS] Scored {idx}/{len(candidates)}, computed {computed}, "
                              f"est remaining {remaining:.0f}s")
                except Exception as e:
                    print(f"[WARN] calc_pnl_score failed for {c['ts_code']}: {e}", file=sys.stderr)
                    continue
            print(f"[INFO] Computed {computed} new PnL scores")

        all_scored = [
            c for c in candidates
            if c.get("pnl_score") is not None
            and (PNL_SCORE_MIN is None or float(c["pnl_score"]) >= PNL_SCORE_MIN)
        ]
        all_scored.sort(key=lambda x: x["pnl_score"], reverse=True)
        top10 = all_scored[:TOP_N]
        print(f"形态选股结果 — {td_str} (盈亏评分 TOP {TOP_N})")
        print(f"{'='*60}")
        print(f"全市场扫描: {len(all_stocks)} 只")
        print(f"形态匹配: {len(candidates)} 只")
        print(f"有盈亏评分: {len(all_scored)} 只（含实时计算）")
        print(f"入选 TOP {TOP_N}: {len(top10)} 只")
        print(f"\n{'代码':<10} {'名称':<12} {'盈亏分':>6}  {'形态特征'}")
        print('-' * 62)
        for c in top10:
            print(f"{c['symbol']:<10} {c['name']:<12} {c['pnl_score']:>6.1f}  {c['reasons']}")

        # 3. 板块/题材聚类：基于最终入选股票补充行业与概念标签。
        sector_info = enrich_candidates_with_sector(conn, top10)
        print_sector_summary(sector_info, top10)
        # 3.5 计算板块题材推荐/规避
        print("\n[INFO] 计算板块题材推荐/规避（基于东方财富板块资金流数据）...")
        try:
            recommendation = compute_and_store_sector_recommendation(conn, td_str)
            _print_sector_recommendation(recommendation)
            print()
        except Exception as exc:
            conn.rollback()
            print(f"[WARN] 板块题材推荐计算失败（不影响形态选股主流程）: {exc}")
            recommendation = None


        # 4. 写入：current + history + stock_pool 兼容层
        print(f"[STAGE] write_start rss={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}KB elapsed={time.time() - _start:.1f}s")
        if not dry_run:
            run_id = f"pattern_selector:{td_str}:{datetime.now().strftime('%Y%m%d%H%M%S')}"
            print(f"\n[WRITE] 写入形态股票池 current/history + stock_pool 兼容层...")
            try:
                write_pattern_pool(conn, top10, td_str, run_id, sector_info)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            print(f"[WRITE] 已写入 {len(top10)} 条：current 已更新，history 已幂等追加，stock_pool 兼容层已刷新")
        else:
            print("\n[DRY-RUN] 未写入数据库")

    finally:
        conn.close()





def compute_and_store_sector_recommendation(conn, trade_date_str: str):
    """调用 sector 模块完整计算板块题材推荐/规避，并写入日表。"""
    from skills.SupremeFormless.sector.sector_analyzer import SectorAnalyzer
    from skills.SupremeFormless.sector.sector_fetcher import SectorFetcher

    datasets = SectorFetcher().fetch(trade_date=trade_date_str)
    recommendation = SectorAnalyzer().recommend(datasets, trade_date=trade_date_str)
    _store_sector_recommendation_db(conn, recommendation, trade_date_str)
    top = list(getattr(recommendation, "top", []) or [])[:3]
    avoid = list(getattr(recommendation, "avoid", []) or [])[:3]
    print(f"[INFO] 板块题材推荐已写入 sector_recommendation_daily: 推荐{len(top)}条, 规避{len(avoid)}条")
    return recommendation


def _store_sector_recommendation_db(conn, recommendation, trade_date_str: str) -> None:
    """幂等写入每日板块题材推荐/规避结果。"""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.sector_recommendation_daily (
            trade_date DATE NOT NULL,
            category TEXT NOT NULL,
            rank INTEGER NOT NULL,
            sector_code TEXT,
            sector_name TEXT,
            total_score NUMERIC(6,2),
            technical_score NUMERIC(6,2),
            moneyflow_score NUMERIC(6,2),
            topic_score NUMERIC(6,2),
            flags TEXT[],
            detail JSONB DEFAULT '{}',
            created_at TIMESTAMPTZ DEFAULT NOW(),
            PRIMARY KEY (trade_date, category, rank)
        )
        """
    )

    conn.execute(
        "DELETE FROM public.sector_recommendation_daily WHERE trade_date = %s::date",
        (trade_date_str,),
    )

    top = list(getattr(recommendation, "top", []) or [])[:3]
    avoid = list(getattr(recommendation, "avoid", []) or [])[:3]
    rows = [("recommend", top), ("avoid", avoid)]
    for category, scores in rows:
        for rank, score in enumerate(scores, start=1):
            detail = score.to_dict() if hasattr(score, "to_dict") else {}
            identity = getattr(score, "identity", None)
            conn.execute(
                """
                INSERT INTO public.sector_recommendation_daily
                    (trade_date, category, rank, sector_code, sector_name,
                     total_score, technical_score, moneyflow_score, topic_score,
                     flags, detail)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    trade_date_str,
                    category,
                    rank,
                    getattr(identity, "code", None),
                    getattr(identity, "name", None),
                    round(float(getattr(score, "total_score", 0.0) or 0.0), 2),
                    round(float(getattr(score, "technical_score", 0.0) or 0.0), 2),
                    round(float(getattr(score, "moneyflow_score", 0.0) or 0.0), 2),
                    round(float(getattr(score, "topic_score", 0.0) or 0.0), 2),
                    list(getattr(score, "flags", []) or []),
                    json.dumps(detail, ensure_ascii=False, default=str),
                ),
            )


def _print_sector_recommendation(recommendation) -> None:
    """按 SectorReporter 风格打印板块题材推荐/规避结果。"""
    print("板块题材推荐（SectorReporter 计算）：")
    print()
    print("== Top 3 推荐观察 ==")
    top = list(getattr(recommendation, "top", []) or [])[:3]
    if not top:
        print("无满足综合分>=70且资金正常的板块")
    for idx, score in enumerate(top, start=1):
        identity = getattr(score, "identity", None)
        name = getattr(identity, "name", "未知") if identity else "未知"
        code = getattr(identity, "code", "") if identity else ""
        flags = "、".join(getattr(score, "flags", []) or []) or "无"
        print("  {idx}. {name}({code}) 总分 {total:.1f} | 技术 {tech:.1f} 资金 {flow:.1f} 题材 {topic:.1f} | {flags}".format(
            idx=idx, name=name, code=code,
            total=float(getattr(score, "total_score", 0.0) or 0.0),
            tech=float(getattr(score, "technical_score", 0.0) or 0.0),
            flow=float(getattr(score, "moneyflow_score", 0.0) or 0.0),
            topic=float(getattr(score, "topic_score", 0.0) or 0.0),
            flags=flags,
        ))
    print()
    print("== Bottom 3 规避观察 ==")
    avoid = list(getattr(recommendation, "avoid", []) or [])[:3]
    if not avoid:
        print("无满足低分或破位流出条件的板块")
    for idx, score in enumerate(avoid, start=1):
        identity = getattr(score, "identity", None)
        name = getattr(identity, "name", "未知") if identity else "未知"
        code = getattr(identity, "code", "") if identity else ""
        flags = "、".join(getattr(score, "flags", []) or []) or "无"
        print("  {idx}. {name}({code}) 总分 {total:.1f} | 技术 {tech:.1f} 资金 {flow:.1f} 题材 {topic:.1f} | {flags}".format(
            idx=idx, name=name, code=code,
            total=float(getattr(score, "total_score", 0.0) or 0.0),
            tech=float(getattr(score, "technical_score", 0.0) or 0.0),
            flow=float(getattr(score, "moneyflow_score", 0.0) or 0.0),
            topic=float(getattr(score, "topic_score", 0.0) or 0.0),
            flags=flags,
        ))


def validate_pattern_pnl(
    start_date: str | None = None,
    end_date: str | None = None,
    days: int = 20,
) -> dict[str, Any]:
    """回望验证形态选股历史收益，并输出只读调参建议。

    默认分析 1/3/5/10/20 日后续收益；`days` 若不在默认周期内，会额外纳入。
    本函数只读返回报告，不自动修改 VOL_RATIO_MIN/GAP_LOOKBACK_DAYS/TOP_N 等参数。
    """
    try:
        from skills.SupremeFormless.stock_pool.pattern_retrospect import (
            DEFAULT_HORIZONS,
            run_pattern_retrospect,
        )
    except ModuleNotFoundError as exc:
        return {"module": "pattern", "status": "error", "error": f"缺少依赖: {exc}"}

    horizons = tuple(sorted(set((*DEFAULT_HORIZONS, int(days)))))
    return run_pattern_retrospect(start_date=start_date, end_date=end_date, horizons=horizons)


def _tomorrow_is_trading_day() -> bool:
    tomorrow = date.today() + timedelta(days=1)
    if tomorrow.weekday() >= 5:
        return False
    try:
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
        rows = call_tushare(
            "trade_cal", exchange="SSE",
            start_date=tomorrow.strftime("%Y%m%d"),
            end_date=tomorrow.strftime("%Y%m%d"),
        )
        if rows:
            is_open = str(rows[0].get("is_open", 1)).strip().lower() not in {"0", "false", "no", "n", ""}
            if not is_open:
                return False
    except Exception:
        pass
    return True


def main(argv=None):
    if not _tomorrow_is_trading_day():
        print(f"⏭️ 明天非交易日，跳过形态选股")
        return 0

    parser = argparse.ArgumentParser(description="形态选股（盈亏评分 TOP 10）")
    parser.add_argument("--date", help="目标日期 YYYYMMDD")
    parser.add_argument("--dry-run", action="store_true", help="仅预览不写入")
    args = parser.parse_args(argv)
    target = date(int(args.date[:4]), int(args.date[4:6]), int(args.date[6:8])) if args.date else None
    run(target_date=target, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
