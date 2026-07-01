#!/usr/bin/env python3
"""
评分效果验证-闭环 (no_agent script)
==================================
每晚评分再平衡 (20:30) 跑完后，自动分析评分与实际涨跌的相关性，输出结构化验证报告。

分析内容：
1. 相关性：1日/2日/4日窗口，total/tech/fund/data 各维度
2. 分桶胜率：E(<40) ~ A(70+) 五档
3. 评分分布统计
4. 回望表 (hindsight) 状态

输出到 stdout，供 Hermes cron scheduler 捕获并投递 Feishu。
"""

from __future__ import annotations

import sys
import math
from pathlib import Path

# ---- paths ----
WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

VENV_PYTHON = WORKSPACE_ROOT / "skills" / "SupremeFormless" / "venv" / "bin" / "python"


def main() -> int:
    from skills.SupremeFormless.core.settings import get_db_url
    import psycopg2

    conn = psycopg2.connect(get_db_url())
    conn.set_session(autocommit=True)
    cur = conn.cursor()

    try:
        # ---- 1. 获取最近交易日 ----
        cur.execute("SELECT DISTINCT trade_date FROM public.stock_daily ORDER BY trade_date DESC LIMIT 5")
        dates = [r[0] for r in cur.fetchall()]
        if len(dates) < 2:
            print(f"[SILENT] 交易日不足 (got {len(dates)})")
            return 0

        d_today = dates[0]
        d_prev = dates[1]
        print(f"📊 分析窗口: 最新交易日={d_today}, 前一日={d_prev}")

        # ---- 2. 获取最新评分 ----
        cur.execute("""
            SELECT DISTINCT ON (ts_code) ts_code,
                   total_score, tech_score, fund_score, data_score, created_at
            FROM public.stock_score
            ORDER BY ts_code, created_at DESC
        """)
        scores = {}
        for r in cur.fetchall():
            scores[r[0]] = {
                "total": float(r[1]) if r[1] is not None else None,
                "tech": float(r[2]) if r[2] is not None else None,
                "fund": float(r[3]) if r[3] is not None else None,
                "data": float(r[4]) if r[4] is not None else None,
            }

        print(f"评分样本数: {len(scores)}")

        # 基准值（历史参考）
        benchmarks = {
            "1d_total": -0.004,
            "1d_tech": -0.024,
            "1d_fund": 0.061,
            "4d_total": 0.355,
            "4d_tech": 0.438,
            "4d_fund": -0.030,
            "4d_data": -0.107,
        }

        ALL_DIMS = ["total", "tech", "fund", "data"]
        windows = [
            ("1日", dates[1], dates[0]),
            ("2日", dates[2] if len(dates) > 2 else dates[1], dates[0]),
            ("4日", dates[4] if len(dates) > 4 else dates[2] if len(dates) > 2 else dates[1], dates[0]),
        ]

        corr_results = {}  # label -> {dim -> (corr, n)}

        for label, d1, d2 in windows:
            cur.execute("""
                SELECT a.ts_code,
                       ROUND(((b.close - a.close) / a.close * 100)::numeric, 2)
                FROM public.stock_daily a
                JOIN public.stock_daily b ON a.ts_code = b.ts_code
                WHERE a.trade_date = %s AND b.trade_date = %s
            """, (d1, d2))
            prices_raw = cur.fetchall()
            prices = {r[0]: float(r[1]) if r[1] is not None else None for r in prices_raw}

            # 计算相关性
            import numpy as np

            for dim in ALL_DIMS:
                common = [
                    c for c in scores
                    if c in prices and prices[c] is not None
                    and scores[c][dim] is not None
                ]
                if len(common) < 50:
                    continue
                vals = np.array([scores[c][dim] for c in common], dtype=float)
                pcts = np.array([prices[c] for c in common], dtype=float)
                mask = ~(np.isnan(vals) | np.isnan(pcts))
                if mask.sum() < 50:
                    continue
                corr = np.corrcoef(vals[mask], pcts[mask])[0, 1]
                if label not in corr_results:
                    corr_results[label] = {}
                corr_results[label][dim] = (corr, int(mask.sum()))

        # ---- 3. 输出报告 ----
        print()
        print("=" * 60)
        print(f"📊 评分效果验证报告（{d_today}）")
        print("=" * 60)
        print()

        # 相关性表
        print("## 相关性")
        header = f"| {'窗口':<4} | {'total':>7} | {'tech':>7} | {'fund':>7} | {'data':>7} |"
        print(header)
        print("|" + "-" * (len(header) - 2) + "|")
        for label in ["1日", "2日", "4日"]:
            if label not in corr_results:
                continue
            cells = [label]
            for dim in ALL_DIMS:
                if dim in corr_results[label]:
                    corr, n = corr_results[label][dim]
                    cells.append(f"{corr:+.4f}")
                else:
                    cells.append("N/A")
            print(f"| {' | '.join(cells)} |")

        # 分桶胜率（用最后一个有效窗口）
        last_label = None
        for label in ["4日", "2日", "1日"]:
            if label in corr_results:
                last_label = label
                break

        if last_label:
            # 获取该窗口的价格数据
            _, d1_win, d2_win = [w for w in windows if w[0] == last_label][0]
            cur.execute("""
                SELECT a.ts_code,
                       ROUND(((b.close - a.close) / a.close * 100)::numeric, 2)
                FROM public.stock_daily a
                JOIN public.stock_daily b ON a.ts_code = b.ts_code
                WHERE a.trade_date = %s AND b.trade_date = %s
            """, (d1_win, d2_win))
            prices_win = {r[0]: float(r[1]) if r[1] is not None else None for r in cur.fetchall()}

            common_win = [
                c for c in scores
                if c in prices_win and prices_win[c] is not None
                and scores[c]["total"] is not None
            ]

            print()
            print(f"## 分桶胜率（{last_label}窗口，n={len(common_win)}）")
            print(f"| 桶 | n | 胜率 | 均涨 |")
            print(f"|---|----|------|------|")
            buckets = [
                (0, 40, "E:<40"),
                (40, 50, "D:40-50"),
                (50, 60, "C:50-60"),
                (60, 70, "B:60-70"),
                (70, 101, "A:70+"),
            ]
            for lo, hi, b_label in buckets:
                bucket = [c for c in common_win if lo <= scores[c]["total"] < hi]
                if len(bucket) < 3:
                    continue
                pcts_b = [v for v in (prices_win[c] for c in bucket) if v is not None]
                if not pcts_b:
                    continue
                wins = sum(1 for p in pcts_b if p is not None and p > 0)
                avg = sum(pcts_b) / len(pcts_b)
                print(f"| {b_label:<8} | {len(bucket):<3} | {wins / len(pcts_b) * 100:.0f}% | {avg:+.2f}% |")

        # 评分分布
        print()
        print("## 评分分布")
        dim_data = {}
        for dim in ALL_DIMS:
            vals = [scores[c][dim] for c in scores if scores[c][dim] is not None]
            if not vals:
                continue
            mean = sum(vals) / len(vals)
            variance = sum((v - mean) ** 2 for v in vals) / len(vals)
            std = math.sqrt(variance)
            dim_data[dim] = {"mean": mean, "std": std, "min": min(vals), "max": max(vals)}

        print(f"| 维度 | 均值 | 标准差 | 范围 |")
        print(f"|------|------|--------|------|")
        for dim in ALL_DIMS:
            if dim in dim_data:
                d = dim_data[dim]
                print(f"| {dim:<5} | {d['mean']:.1f} | {d['std']:.1f} | {d['min']:.1f}–{d['max']:.1f} |")

        # 回望表状态
        print()
        print("## 回望状态")
        for t in ["hindsight_claim", "hindsight_task", "hindsight_validation"]:
            try:
                cur.execute(f"SELECT count(*) FROM hindsight.{t}")
                cnt = cur.fetchone()[0]
                marker = " ⚠️" if cnt == 0 else ""
                print(f"- {t}: **{cnt} 行**{marker}")
            except Exception:
                print(f"- {t}: ERROR (表不存在)")

        # 结论：对比基准
        print()
        print("## 结论")
        print()
        # 对比基准
        d4_total = corr_results.get("4日", {}).get("total", (None, 0))[0]
        d1_total = corr_results.get("1日", {}).get("total", (None, 0))[0]

        if d4_total is not None and d4_total < 0.10:
            print(f"⚠️ **4日 total_corr={d4_total:.4f}，持续低于 0.10 阈值，需要调优。**")
        if d1_total is not None:
            delta = d1_total - benchmarks["1d_total"]
            arrow = "✅" if delta > 0 else "❌"
            print(f"- 1日 total_corr: 基准 {benchmarks['1d_total']:+.4f} → 当前 {d1_total:+.4f} ({arrow} {delta:+.4f})")
        if d4_total is not None:
            delta = d4_total - benchmarks["4d_total"]
            arrow = "✅" if delta > 0 else "❌"
            print(f"- 4日 total_corr: 基准 {benchmarks['4d_total']:+.4f} → 当前 {d4_total:+.4f} ({arrow} {delta:+.4f})")

        # 检查回望表
        hindsight_empty = False
        for t in ["hindsight_claim", "hindsight_task", "hindsight_validation"]:
            try:
                cur.execute(f"SELECT count(*) FROM hindsight.{t}")
                if cur.fetchone()[0] == 0:
                    hindsight_empty = True
            except Exception:
                hindsight_empty = True
        if hindsight_empty:
            print("⚠️ **回望闭环未启动。**")

        return 0

    except Exception as exc:
        print(f"[ERROR] 评分验证脚本异常: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
