#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fine-grid stop-loss sweep: 5.0%-7.5% at 0.1% step (26 points).

Only simulates lots in short_lt_5d and mid_5_20d holding buckets.
Reuses dataclass, DB functions, and simulation engine from stop_loss_sweep.py.

Read-only: no writes to strategies/ constants or live accounting.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np

# ── Path setup ──────────────────────────────────────────────────
_SCRIPT_DIR = Path(__file__).resolve().parent
_SKILL_ROOT = _SCRIPT_DIR.parents[1]   # skills/SupremeFormless
_WORKSPACE = _SKILL_ROOT.parents[1]     # skills/
for _p in (str(_WORKSPACE), str(_SKILL_ROOT), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# ── Reuse from main sweep script ────────────────────────────────
from stop_loss_sweep import (  # noqa: E402
    SweepParams,
    LotEpisode,
    SimResult,
    open_conn,
    run_validation,
    run_parameter_set,
    DEFAULT_SLIPPAGE_RATE,
    TRADE_FEE_RATE,
    STAMP_TAX_RATE,
    REPORT_DIR,
    _holding_days,
    _to_date,
    build_daily_equity_curve,
    calc_max_drawdown,
    calc_sharpe,
)

# ── Fine grid ───────────────────────────────────────────────────
# 5.0%, 5.1%, ..., 7.5%  →  26 points
FINE_GRID = [round(x * 0.001, 4) for x in range(50, 76)]

TARGET_BUCKETS = {"short_lt_5d", "mid_5_20d"}


# ── Helpers ─────────────────────────────────────────────────────

def classify_lot_bucket(lot: LotEpisode, bars_index: dict) -> str:
    """Pre-compute holding_bucket for a lot (same logic as assign_groups)."""
    if lot.actual_exit_dt is None:
        return "censored_open"
    bi = bars_index.get(lot.ts_code)
    actual_hd = _holding_days(lot.entry_dt.date(), lot.actual_exit_dt.date(), bi)
    if actual_hd is None:
        return "unknown"
    elif actual_hd < 5:
        return "short_lt_5d"
    elif actual_hd <= 20:
        return "mid_5_20d"
    else:
        return "long_gt_20d"


def calc_trade_metrics(results: list[SimResult]) -> dict:
    """Trade-level metrics for a subset of SimResults."""
    closed = [r for r in results if r.exit_reason in ("stop_loss", "actual_exit_before_stop")]
    wins = [r for r in closed if r.net_pnl is not None and r.net_pnl > 0]
    losses = [r for r in closed if r.net_pnl is not None and r.net_pnl <= 0]

    avg_win = float(np.mean([r.net_pnl for r in wins])) if wins else 0.0
    avg_loss = float(np.mean([abs(r.net_pnl) for r in losses])) if losses else 0.0

    stop_lots = [r for r in closed if r.exit_reason == "stop_loss"]
    pnl_vals: list[float] = [float(r.net_pnl) for r in closed if r.net_pnl is not None]

    return {
        "trade_count": len(closed),
        "win_rate": len(wins) / len(closed) if closed else None,
        "total_pnl": float(sum(pnl_vals)) if pnl_vals else 0.0,
        "avg_pnl": float(np.mean(pnl_vals)) if pnl_vals else None,
        "payoff": avg_win / avg_loss if avg_loss > 0 else None,
        "stop_hit_rate": len(stop_lots) / len(closed) if closed else None,
    }


def fmt_pct(x, digits=2):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "N/A"
    return f"{x * 100:.{digits}f}%"


def fmt_num(x, digits=2):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "N/A"
    return f"{x:.{digits}f}"


# ── Main pipeline ───────────────────────────────────────────────

def run_fine_sweep(start_date: str, end_date: str):
    today_str = datetime.now().strftime("%Y%m%d")
    cutoff_date = datetime.strptime(end_date, "%Y-%m-%d").date()

    print("[1/3] Connecting to DB and running validation...")
    with open_conn() as conn:
        validation = run_validation(conn, start_date, end_date)

    lots_all = validation["_lots"]
    bars_index = validation["_bars_index"]
    bars = validation["_bars"]

    all_dates_list = sorted(set(_to_date(v) for v in bars["trade_date"].values))

    # Pre-classify lots by holding bucket
    lot_buckets: dict[str, str] = {}
    for lot in lots_all:
        lot_buckets[lot.lot_id] = classify_lot_bucket(lot, bars_index)

    target_lots = [l for l in lots_all if lot_buckets[l.lot_id] in TARGET_BUCKETS]
    short_lots = [l for l in lots_all if lot_buckets[l.lot_id] == "short_lt_5d"]
    mid_lots = [l for l in lots_all if lot_buckets[l.lot_id] == "mid_5_20d"]

    print(f"  Total lots: {len(lots_all)}")
    print(f"  Target lots (short+mid): {len(target_lots)} "
          f"(short={len(short_lots)}, mid={len(mid_lots)})")
    print(f"  Excluded: long_gt_20d={sum(1 for v in lot_buckets.values() if v == 'long_gt_20d')}, "
          f"censored={sum(1 for v in lot_buckets.values() if v == 'censored_open')}")

    capital_combined = sum(l.gross_buy_cost for l in target_lots)
    capital_short = sum(l.gross_buy_cost for l in short_lots)
    capital_mid = sum(l.gross_buy_cost for l in mid_lots)

    print(f"  Capital: combined=¥{capital_combined:,.0f}, "
          f"short=¥{capital_short:,.0f}, mid=¥{capital_mid:,.0f}")

    # ── Sweep ───────────────────────────────────────────────────
    print(f"\n[2/3] Running fine sweep ({len(FINE_GRID)} points, 5.0%-7.5%, 0.1% step)...")

    combined_rows = []
    short_rows = []
    mid_rows = []

    for stop_pct in FINE_GRID:
        params = SweepParams(
            stop_mode="fixed",
            hard_stop_pct=stop_pct,
            trigger_mode="close_next_open",
            slippage_rate=DEFAULT_SLIPPAGE_RATE,
        )

        # Simulate all target lots (assign_groups sets holding_bucket on results)
        results_all, equity_all, _ = run_parameter_set(
            target_lots, bars_index, all_dates_list, params,
            capital_combined, cutoff_date, assign_groups_flag=True,
        )

        # Split by bucket
        short_res = [r for r in results_all if r.holding_bucket == "short_lt_5d"]
        mid_res = [r for r in results_all if r.holding_bucket == "mid_5_20d"]

        # ── Combined metrics ────────────────────────────────────
        cm = calc_trade_metrics(results_all)
        cm["stop_pct"] = stop_pct
        cm["max_dd"] = calc_max_drawdown(equity_all)
        cm["sharpe"] = calc_sharpe(equity_all)
        combined_rows.append(cm)

        # ── Short-only metrics ──────────────────────────────────
        sm = calc_trade_metrics(short_res)
        sm["stop_pct"] = stop_pct
        eq_s = build_daily_equity_curve(short_res, bars_index, all_dates_list, capital_short)
        sm["max_dd"] = calc_max_drawdown(eq_s)
        sm["sharpe"] = calc_sharpe(eq_s)
        short_rows.append(sm)

        # ── Mid-only metrics ────────────────────────────────────
        mm = calc_trade_metrics(mid_res)
        mm["stop_pct"] = stop_pct
        eq_m = build_daily_equity_curve(mid_res, bars_index, all_dates_list, capital_mid)
        mm["max_dd"] = calc_max_drawdown(eq_m)
        mm["sharpe"] = calc_sharpe(eq_m)
        mid_rows.append(mm)

        print(f"  stop={stop_pct:.1%}: pnl={cm['total_pnl']:>12,.0f}  "
              f"wr={fmt_pct(cm['win_rate'], 1):>6}  "
              f"payoff={fmt_num(cm['payoff']):>5}  "
              f"hit={fmt_pct(cm['stop_hit_rate'], 1):>6}  "
              f"mdd={fmt_pct(cm['max_dd']):>7}  "
              f"sharpe={fmt_num(cm['sharpe']):>5}")

    # ── Output ─────────────────────────────────────────────────
    print(f"\n[3/3] Writing outputs...")
    md_path = REPORT_DIR / f"stop_loss_sweep_fine_{today_str}.md"
    csv_path = REPORT_DIR / f"stop_loss_sweep_fine_{today_str}.csv"

    _write_csv(csv_path, combined_rows, short_rows, mid_rows)
    _write_markdown(
        md_path, combined_rows, short_rows, mid_rows,
        start_date, end_date,
        len(target_lots), len(short_lots), len(mid_lots),
        capital_combined, capital_short, capital_mid,
        validation,
    )

    print(f"\n✅ Outputs:")
    print(f"  MD:  {md_path}")
    print(f"  CSV: {csv_path}")

    _print_key_findings(combined_rows, short_rows, mid_rows)
    return combined_rows, short_rows, mid_rows


# ── CSV writer ──────────────────────────────────────────────────

def _write_csv(path, combined, short, mid):
    cols = [
        "table", "stop_pct", "trade_count", "win_rate", "total_pnl",
        "avg_pnl", "payoff", "stop_hit_rate", "max_dd", "sharpe",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=cols)
        writer.writeheader()
        for label, rows in [("combined", combined), ("short_lt_5d", short), ("mid_5_20d", mid)]:
            for r in rows:
                writer.writerow({"table": label, **r})


# ── Markdown writer ─────────────────────────────────────────────

def _write_markdown(
    path, combined, short, mid,
    start_date, end_date,
    n_target, n_short, n_mid,
    cap_combined, cap_short, cap_mid,
    validation,
):
    L = []
    w = L.append

    w("# Stop Loss Fine-Grid Sweep Report")
    w("")
    w(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    w("")
    w("## 1. Run Card")
    w("")
    w(f"- **data_window**: {start_date} ~ {end_date}")
    w(f"- **grid**: 5.0% ~ 7.5% at 0.1% step ({len(FINE_GRID)} points)")
    w(f"- **buckets**: short_lt_5d + mid_5_20d only")
    w(f"- **trigger_mode**: close_next_open")
    w(f"- **slippage**: 5bp (0.0005)")
    w(f"- **costs**: fee={TRADE_FEE_RATE}, stamp={STAMP_TAX_RATE}")
    w(f"- **adjustment**: front-adjusted, entry-anchored")
    w(f"- **lots**: target={n_target} (short={n_short}, mid={n_mid})")
    w(f"- **excluded**: long_gt_20d, censored_open")
    w(f"- **capital**: combined=¥{cap_combined:,.0f}, short=¥{cap_short:,.0f}, mid=¥{cap_mid:,.0f}")
    w(f"- **source_trades**: {validation['total_trades']} raw, {validation['excluded']['total_excluded_trades']} excluded")
    w(f"- **methodology**: identical to main sweep — real vs simulated exit by time priority")
    w("")

    # ── Section 2: Combined table ───────────────────────────────
    w("## 2. Combined (short_lt_5d + mid_5_20d)")
    w("")
    _write_table(w, combined, highlight=0.062)
    w("")

    # ── Section 3: Short-only ───────────────────────────────────
    w("## 3. Short-only (short_lt_5d)")
    w("")
    _write_table(w, short, highlight=0.062)
    w("")

    # ── Section 4: Mid-only ─────────────────────────────────────
    w("## 4. Mid-only (mid_5_20d)")
    w("")
    _write_table(w, mid, highlight=0.062)
    w("")

    # ── Section 5: 6.2% spotlight ───────────────────────────────
    w("## 5. 6.2% Spotlight")
    w("")
    _write_spotlight(w, combined, short, mid)
    w("")

    # ── Section 6: Extreme value locations ──────────────────────
    w("## 6. Extreme Value Locations")
    w("")
    _write_extremes(w, combined, "combined")
    w("")
    _write_extremes(w, short, "short_lt_5d")
    w("")
    _write_extremes(w, mid, "mid_5_20d")
    w("")

    # ── Section 7: 5-point comparison 6.0-6.4% ─────────────────
    w("## 7. 5-Point Comparison: 6.0% / 6.1% / 6.2% / 6.3% / 6.4%")
    w("")
    _write_5pt(w, combined, "combined")
    w("")
    _write_5pt(w, short, "short_lt_5d")
    w("")
    _write_5pt(w, mid, "mid_5_20d")
    w("")

    # ── Section 8: Trigger rate staircase ───────────────────────
    w("## 8. Stop-Hit Rate Staircase (5.0% -> 7.5%)")
    w("")
    _write_staircase(w, combined, "combined")
    w("")
    _write_staircase(w, short, "short_lt_5d")
    w("")
    _write_staircase(w, mid, "mid_5_20d")
    w("")

    # ── Section 9: Conclusions ──────────────────────────────────
    w("## 9. Key Conclusions")
    w("")
    _write_conclusions(w, combined, short, mid)
    w("")

    # ── Limitations ─────────────────────────────────────────────
    w("## 10. Limitations")
    w("")
    w("- Same daily-bar limitations as main sweep (no intraday paths).")
    w("- Holding buckets are classified by *actual* exit date (ex-post), not simulated.")
    w("- max_dd/sharpe computed on equity curve of filtered lots only (no cross-bucket capital allocation).")
    w("- No reinvestment of freed capital from early stop exits.")
    w("- **Do NOT change live risk parameters based on this report alone.**")
    w("")

    path.write_text("\n".join(L), encoding="utf-8")


def _write_table(w, rows, highlight=None):
    w("| stop_pct | win_rate | total_pnl | avg_pnl | payoff | stop_hit | max_dd | sharpe | trades |")
    w("|----------|----------|-----------|---------|--------|----------|--------|--------|--------|")
    for r in sorted(rows, key=lambda x: x["stop_pct"]):
        star = " <==" if highlight is not None and abs(r["stop_pct"] - highlight) < 0.0005 else ""
        w(
            f"| {r['stop_pct']:.1%}{star} "
            f"| {fmt_pct(r['win_rate'], 2)} "
            f"| {r['total_pnl']:,.0f} "
            f"| {fmt_num(r['avg_pnl'])} "
            f"| {fmt_num(r['payoff'])} "
            f"| {fmt_pct(r['stop_hit_rate'], 2)} "
            f"| {fmt_pct(r['max_dd'])} "
            f"| {fmt_num(r['sharpe'])} "
            f"| {r['trade_count']} |"
        )


def _find_row(rows, pct):
    for r in rows:
        if abs(r["stop_pct"] - pct) < 0.0005:
            return r
    return None


def _write_spotlight(w, combined, short, mid):
    pct = 0.062
    for label, rows in [("combined", combined), ("short_lt_5d", short), ("mid_5_20d", mid)]:
        r = _find_row(rows, pct)
        if r is None:
            w(f"- **{label}**: 6.2% not found (grid error)")
            continue
        valid = [x for x in rows if x["total_pnl"] is not None]
        rank_pnl = sorted(valid, key=lambda x: x["total_pnl"], reverse=True)
        rank_wr = sorted(valid, key=lambda x: x["win_rate"] or 0, reverse=True)
        rank_payoff = sorted(valid, key=lambda x: x["payoff"] or 0, reverse=True)
        rank_mdd = sorted(valid, key=lambda x: x["max_dd"], reverse=True)
        rank_sharpe = sorted(valid, key=lambda x: x["sharpe"] or -999, reverse=True)
        rank_hit = sorted(valid, key=lambda x: x["stop_hit_rate"] or 0, reverse=True)

        def _rank(lst):
            for i, x in enumerate(lst):
                if abs(x["stop_pct"] - pct) < 0.0005:
                    return i + 1
            return "?"

        w(f"### {label} @ 6.2%")
        w(f"- win_rate: {fmt_pct(r['win_rate'], 2)} (rank {_rank(rank_wr)}/{len(valid)} by win_rate)")
        w(f"- total_pnl: {r['total_pnl']:,.0f} (rank {_rank(rank_pnl)}/{len(valid)} by total_pnl)")
        w(f"- avg_pnl: {fmt_num(r['avg_pnl'])}")
        w(f"- payoff: {fmt_num(r['payoff'])} (rank {_rank(rank_payoff)}/{len(valid)} by payoff)")
        w(f"- stop_hit: {fmt_pct(r['stop_hit_rate'], 2)} (rank {_rank(rank_hit)}/{len(valid)} by stop_hit desc)")
        w(f"- max_dd: {fmt_pct(r['max_dd'])} (rank {_rank(rank_mdd)}/{len(valid)} by max_dd asc=best)")
        w(f"- sharpe: {fmt_num(r['sharpe'])} (rank {_rank(rank_sharpe)}/{len(valid)} by sharpe)")
        w("")


def _write_extremes(w, rows, label):
    valid = [r for r in rows if r["total_pnl"] is not None]
    if not valid:
        w(f"### {label}: no valid data")
        return
    w(f"### {label}")

    best_pnl = max(valid, key=lambda x: x["total_pnl"])
    best_wr = max(valid, key=lambda x: x["win_rate"] or 0)
    best_payoff = max(valid, key=lambda x: x["payoff"] or 0)
    best_mdd = max(valid, key=lambda x: x["max_dd"])  # max_dd is negative, max = smallest abs
    best_sharpe = max(valid, key=lambda x: x["sharpe"] or -999)

    w(f"- **Max total_pnl**: {best_pnl['stop_pct']:.1%} -> {best_pnl['total_pnl']:,.0f}")
    w(f"- **Max win_rate**: {best_wr['stop_pct']:.1%} -> {fmt_pct(best_wr['win_rate'], 2)}")
    w(f"- **Max payoff**: {best_payoff['stop_pct']:.1%} -> {fmt_num(best_payoff['payoff'])}")
    w(f"- **Min max_dd**: {best_mdd['stop_pct']:.1%} -> {fmt_pct(best_mdd['max_dd'])}")
    w(f"- **Max sharpe**: {best_sharpe['stop_pct']:.1%} -> {fmt_num(best_sharpe['sharpe'])}")


def _write_5pt(w, rows, label):
    pcts = [0.060, 0.061, 0.062, 0.063, 0.064]
    subset = []
    for p in pcts:
        r = _find_row(rows, p)
        if r:
            subset.append(r)
    if len(subset) < 2:
        w(f"### {label}: insufficient data")
        return
    w(f"### {label}")
    w("")
    w("| stop_pct | total_pnl | win_rate | payoff | stop_hit | max_dd | sharpe |")
    w("|----------|-----------|----------|--------|----------|--------|--------|")
    for r in subset:
        star = " <==" if abs(r["stop_pct"] - 0.062) < 0.0005 else ""
        w(
            f"| {r['stop_pct']:.1%}{star} "
            f"| {r['total_pnl']:,.0f} "
            f"| {fmt_pct(r['win_rate'], 2)} "
            f"| {fmt_num(r['payoff'])} "
            f"| {fmt_pct(r['stop_hit_rate'], 2)} "
            f"| {fmt_pct(r['max_dd'])} "
            f"| {fmt_num(r['sharpe'])} |"
        )
    pnl_vals = [r["total_pnl"] for r in subset]
    spread = max(pnl_vals) - min(pnl_vals)
    mean_pnl = float(np.mean(pnl_vals))
    w("")
    w(f"- PnL spread (max-min): {spread:,.0f}")
    w(f"- PnL mean: {mean_pnl:,.0f}")
    if mean_pnl != 0:
        w(f"- PnL CV (sigma/mu): {float(np.std(pnl_vals)) / abs(mean_pnl) * 100:.1f}%")
    else:
        w("- PnL CV: N/A")
    best = max(subset, key=lambda x: x["total_pnl"])
    worst = min(subset, key=lambda x: x["total_pnl"])
    w(f"- Best: {best['stop_pct']:.1%} ({best['total_pnl']:,.0f}), Worst: {worst['stop_pct']:.1%} ({worst['total_pnl']:,.0f})")
    r62 = _find_row(subset, 0.062)
    if r62:
        is_peak = r62["total_pnl"] == max(pnl_vals)
        w(f"- **6.2% is {'a LOCAL PEAK' if is_peak else 'NOT a local peak'}** "
          f"among 6.0-6.4% range")


def _write_staircase(w, rows, label):
    w(f"### {label}")
    w("")
    w("| stop_pct | stop_hit | delta vs prev |")
    w("|----------|----------|---------------|")
    prev = None
    for r in sorted(rows, key=lambda x: x["stop_pct"]):
        hit = r["stop_hit_rate"]
        delta = ""
        if prev is not None and hit is not None:
            d = hit - prev
            delta = f"{d * 100:+.2f}pp"
        w(f"| {r['stop_pct']:.1%} | {fmt_pct(hit, 2)} | {delta} |")
        if hit is not None:
            prev = hit


def _write_conclusions(w, combined, short, mid):
    valid = [r for r in combined if r["total_pnl"] is not None]
    best_pnl = max(valid, key=lambda x: x["total_pnl"])
    best_sharpe = max(valid, key=lambda x: x["sharpe"] or -999)
    best_wr = max(valid, key=lambda x: x["win_rate"] or 0)

    r70 = _find_row(combined, 0.070)
    r62 = _find_row(combined, 0.062)

    w(f"- **Combined best total_pnl**: {best_pnl['stop_pct']:.1%} -> {best_pnl['total_pnl']:,.0f}")
    w(f"- **Combined best sharpe**: {best_sharpe['stop_pct']:.1%} -> {fmt_num(best_sharpe['sharpe'])}")
    w(f"- **Combined best win_rate**: {best_wr['stop_pct']:.1%} -> {fmt_pct(best_wr['win_rate'], 2)}")

    if r70:
        w(f"- **7.0% reference**: pnl={r70['total_pnl']:,.0f}, sharpe={fmt_num(r70['sharpe'])}, "
          f"wr={fmt_pct(r70['win_rate'], 2)}")

    best_pct = best_pnl["stop_pct"]
    is_integer = abs(best_pct * 100 - round(best_pct * 100)) < 0.01
    w(f"- **Best stop_pct {'IS' if is_integer else 'is NOT'} an integer**: {best_pct:.1%}")

    if r62:
        r60 = _find_row(combined, 0.060)
        r70v = _find_row(combined, 0.070)
        if r60 and r70v:
            pnl62 = r62["total_pnl"]
            pnl60 = r60["total_pnl"]
            pnl70 = r70v["total_pnl"]
            diff_60 = (pnl62 - pnl60) / abs(pnl60) * 100 if pnl60 else float("inf")
            diff_70 = (pnl62 - pnl70) / abs(pnl70) * 100 if pnl70 else float("inf")
            w(f"- **6.2% vs 6.0%**: pnl diff = {diff_60:+.1f}% ({pnl62:,.0f} vs {pnl60:,.0f})")
            w(f"- **6.2% vs 7.0%**: pnl diff = {diff_70:+.1f}% ({pnl62:,.0f} vs {pnl70:,.0f})")

            window = [_find_row(combined, p) for p in [0.060, 0.061, 0.062, 0.063, 0.064]]
            window = [r for r in window if r]
            pnl_window = [r["total_pnl"] for r in window]
            cv = float(np.std(pnl_window)) / abs(float(np.mean(pnl_window))) * 100 if np.mean(pnl_window) else 0
            sensitivity = "LOW (flat plateau)" if cv < 2 else "MODERATE" if cv < 5 else "HIGH"
            w(f"- **6.0-6.4% PnL CV**: {cv:.1f}% -- {sensitivity}")

    w(f"- **Next step**: if 6.0-6.4% window is flat (CV<2%), no further 0.05% sub-grid needed.")


# ── Console summary ─────────────────────────────────────────────

def _print_key_findings(combined, short, mid):
    valid = [r for r in combined if r["total_pnl"] is not None]
    best_pnl = max(valid, key=lambda x: x["total_pnl"])
    best_sharpe = max(valid, key=lambda x: x["sharpe"] or -999)
    r62 = _find_row(combined, 0.062)
    r70 = _find_row(combined, 0.070)

    print("\n" + "=" * 70)
    print("FINE SWEEP KEY FINDINGS")
    print("=" * 70)
    print(f"  Combined best total_pnl:  {best_pnl['stop_pct']:.1%} -> Y{best_pnl['total_pnl']:,.0f}")
    print(f"  Combined best sharpe:     {best_sharpe['stop_pct']:.1%} -> {best_sharpe['sharpe']:.3f}")
    if r62:
        print(f"  6.2% combined:            pnl=Y{r62['total_pnl']:,.0f}, wr={fmt_pct(r62['win_rate'],1)}, "
              f"sharpe={r62['sharpe']:.3f}")
    if r70:
        print(f"  7.0% combined:            pnl=Y{r70['total_pnl']:,.0f}, wr={fmt_pct(r70['win_rate'],1)}, "
              f"sharpe={r70['sharpe']:.3f}")
    if r62 and r70:
        diff = (r62["total_pnl"] - r70["total_pnl"]) / abs(r70["total_pnl"]) * 100
        print(f"  6.2% vs 7.0% pnl diff:    {diff:+.1f}%")
    print("=" * 70)


# ── CLI ─────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Fine-grid stop-loss sweep (0.1% step)")
    parser.add_argument("--start-date", default="2022-10-31")
    parser.add_argument("--end-date", default="2026-06-18")
    args = parser.parse_args()
    run_fine_sweep(args.start_date, args.end_date)


if __name__ == "__main__":
    main()
