# -*- coding: utf-8 -*-
"""
数据获取层 — 行情、估值、财务、机构观点。
基于 SupremeFormless 已有的 tushare_mcp_client / akshare_client / DB。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

# ── 路径引导 ──────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parents[2]
import sys

for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from skills.SupremeFormless.core.settings import ensure_project_paths
from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
from skills.SupremeFormless.data.akshare_client import default_client as akshare_client

ensure_project_paths()

# ── 行情 ──────────────────────────────────────────────


def _parse_market(ts_code: str) -> tuple[str, str]:
    """拆分 ts_code 为 (symbol, exchange)。exchange ∈ {SH, SZ, BJ, HK, US, TW}."""
    code, sep, suffix = ts_code.partition(".")
    if not sep:
        return ts_code, "SH"
    return code, suffix.upper()


def _fetch_a_share_history(ts_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """A 股日线：tushare daily 优先，akshare fetch_stock_daily 兜底。"""
    try:
        raw = call_tushare("daily", ts_code=ts_code, start_date=start_date, end_date=end_date)
        if raw:
            df = pd.DataFrame(raw)
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            df = df.sort_values("trade_date").reset_index(drop=True)
            df.rename(columns={"vol": "volume", "amount": "amount"}, inplace=True)
            logger.info(f"tushare daily OK: {len(df)} rows for {ts_code}")
            return df
    except Exception as e:
        logger.warning(f"tushare daily failed for {ts_code}: {e}")

    # fallback akshare（用 wrapper 提供的 fetch_stock_daily 方法，stock_zh_a_hist 不存在）
    try:
        rows = akshare_client.fetch_stock_daily(
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
            adjust="qfq",
        )
        if rows:
            df = pd.DataFrame(rows)
            if "trade_date" in df.columns:
                df["trade_date"] = pd.to_datetime(df["trade_date"])
            df = df.sort_values("trade_date").reset_index(drop=True)
            logger.info(f"akshare daily OK: {len(df)} rows for {ts_code}")
            return df
    except Exception as e:
        logger.error(f"akshare daily also failed for {ts_code}: {e}")
    return pd.DataFrame()


def _fetch_hk_history(ts_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """港股日线：tushare pro_hk_daily 优先，Tencent HTTP K-line 兜底。

    tushare pro_hk_daily 需 Tushare Pro 高级积分（>2000），无积分时降级腾讯财经。
    腾讯港股 K 线没有 qfq（不提供前复权），使用原始日线；港股不分红除权频繁，
    对长线回测影响有限。
    """
    # 1) tushare pro_hk_daily（需积分）
    try:
        raw = call_tushare(
            "pro_hk_daily",
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
            adj="qfq",
        )
        if raw:
            df = pd.DataFrame(raw)
            if "trade_date" in df.columns:
                df["trade_date"] = pd.to_datetime(df["trade_date"])
            df = df.sort_values("trade_date").reset_index(drop=True)
            logger.info(f"tushare pro_hk_daily OK: {len(df)} rows for {ts_code}")
            return df
    except Exception as e:
        logger.warning(f"tushare pro_hk_daily failed for {ts_code}: {e}")

    # 2) Tencent HTTP 港股 K-line 兜底
    try:
        import requests
        symbol = ts_code.split(".")[0]
        tencent_code = f"hk{symbol}"
        # count: 估算行数 = 1.5 × 天数（A 股交易日 244/年，港股 245/年，+ 节假日缓冲）
        try:
            from datetime import datetime as _dt
            days = (_dt.strptime(end_date, "%Y%m%d") - _dt.strptime(start_date, "%Y%m%d")).days
            count = max(60, int(days * 0.85))
        except Exception:
            count = 365
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tencent_code},day,,,{count},qfq"
        resp = requests.get(url, timeout=8)
        resp.raise_for_status()
        data = resp.json()
        klines = (
            data.get("data", {}).get(tencent_code, {}).get("qfqday", [])
            or data.get("data", {}).get(tencent_code, {}).get("day", [])
        )
        if not klines:
            logger.warning(f"tencent HK kline empty for {ts_code}")
            return pd.DataFrame()
        records = []
        for row in klines:
            try:
                records.append({
                    "trade_date": pd.to_datetime(row[0]),
                    "open": float(row[1]),
                    "close": float(row[2]),
                    "high": float(row[3]),
                    "low": float(row[4]),
                    "volume": float(row[5]) if len(row) > 5 else 0.0,
                })
            except (ValueError, IndexError):
                continue
        if not records:
            return pd.DataFrame()
        df = pd.DataFrame(records).sort_values("trade_date").reset_index(drop=True)
        # 过滤日期范围
        try:
            from datetime import datetime as _dt
            sd = _dt.strptime(start_date, "%Y%m%d")
            ed = _dt.strptime(end_date, "%Y%m%d")
            mask = (df["trade_date"] >= pd.Timestamp(sd)) & (df["trade_date"] <= pd.Timestamp(ed))
            df = df.loc[mask].reset_index(drop=True)
        except Exception:
            pass
        logger.info(f"tencent HK kline OK: {len(df)} rows for {ts_code}")
        return df
    except Exception as e:
        logger.error(f"tencent HK kline also failed for {ts_code}: {e}")
    return pd.DataFrame()


def _fetch_daily_by_market(ts_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    """多市场日线路由：根据 ts_code 后缀选数据源。"""
    _, exchange = _parse_market(ts_code)
    if exchange in ("SH", "SZ", "BJ"):
        return _fetch_a_share_history(ts_code, start_date, end_date)
    if exchange == "HK":
        return _fetch_hk_history(ts_code, start_date, end_date)
    # US/TW 暂不实现（按本次任务范围）
    logger.warning(f"未实现的市场: {exchange} ({ts_code})，返回空")
    return pd.DataFrame()


def fetch_daily(ts_code: str, start_date: str | None = None, end_date: str | None = None) -> pd.DataFrame:
    """获取日线行情（前复权），多市场路由。

    - A 股 (.SH/.SZ/.BJ): tushare daily → akshare fetch_stock_daily
    - 港股 (.HK): tushare pro_hk_daily → Tencent HTTP K-line

    Returns:
        DataFrame with columns: trade_date, open, high, low, close, vol, amount, pct_chg
    """
    if end_date is None:
        end_date = datetime.now().strftime("%Y%m%d")
    if start_date is None:
        start_date = (datetime.now() - timedelta(days=365)).strftime("%Y%m%d")
    return _fetch_daily_by_market(ts_code, start_date, end_date)


def fetch_latest_price(ts_code: str) -> dict:
    """获取当日最新行情快照。"""
    df = fetch_daily(ts_code, start_date=(datetime.now() - timedelta(days=10)).strftime("%Y%m%d"))
    if df.empty:
        return {"price": None, "pct_chg": None, "volume": None, "amount": None, "turnover": None}
    last = df.iloc[-1]
    return {
        "price": float(last.get("close", 0)),
        "pct_chg": float(last.get("pct_chg", 0)),
        "volume": int(last.get("volume", 0)),
        "amount": float(last.get("amount", 0)),
        "turnover": float(last.get("turnover_rate", 0)) if "turnover_rate" in last else None,
        "trade_date": str(last.get("trade_date", "")),
    }


# ── 估值 ──────────────────────────────────────────────


def _fill_turnover_from_tushare(ts_code: str, result: dict) -> dict:
    """尝试从 tushare daily_basic 补充换手率数据。"""
    try:
        raw = call_tushare("daily_basic", ts_code=ts_code,
                           start_date=(datetime.now() - timedelta(days=5)).strftime("%Y%m%d"),
                           end_date=datetime.now().strftime("%Y%m%d"))
        if raw and raw[0].get("turnover_rate") is not None:
            result["turnover_rate"] = raw[0]["turnover_rate"]
            result["source"] = "db+tushare"
    except Exception as e:
        logger.debug(f"tushare turnover_rate fill failed: {e}")
    return result


def _fetch_valuation_hk(ts_code: str) -> dict:
    """港股估值：DB/tushare 都无 HK 数据，从 Tencent 实时行情拉 pe。

    注：Tencent 港股行情字段顺序与 A 股不同：
      - A 股模板: index 36 是 PE（_QUOTE_FIELD_NAMES 模板）
      - 港股实际: index 37 是总市值（HKD），index 39 才是 PE（TTM）
    """
    try:
        import requests
        symbol = ts_code.split(".")[0]
        tencent_code = f"hk{symbol}"
        url = f"https://qt.gtimg.cn/q={tencent_code}"
        resp = requests.get(url, timeout=5)
        resp.raise_for_status()
        resp.encoding = "gbk"
        line = resp.text.strip()
        if not line or "=" not in line:
            return _empty_valuation()
        content = line.split("=\"", 1)[1].rstrip("\";")
        fields = content.split("~")
        # 港股字段位置（实测）：
        # 3=price, 4=prev_close, 5=open, 6=volume, 31=change, 32=change_pct,
        # 33=high, 34=low, 35=amount, 36=turnover_volume, 37=total_mv(HKD),
        # 39=pe_ttm, 40=high52w
        def _f(idx: int) -> float | None:
            if idx < len(fields):
                try:
                    v = float(fields[idx])
                    return v if v == v else None  # NaN → None
                except (ValueError, TypeError):
                    return None
            return None
        pe_val = _f(39)
        # 过滤异常值：PE 极少超过 1000x，过大视为数据错误
        if pe_val is not None and abs(pe_val) > 1000:
            pe_val = None
        return {
            "trade_date": None,
            "pe_ttm": pe_val,
            "pb": None,  # 腾讯无 PB
            "total_mv": _f(37),
            "circ_mv": None,
            "dv_ratio": None,
            "turnover_rate": None,  # 港股无 turnover_rate 字段
            "source": "tencent_hk",
            "price": _f(3),
            "prev_close": _f(4),
        }
    except Exception as e:
        logger.warning(f"tencent HK valuation failed for {ts_code}: {e}")
        return _empty_valuation()


def _empty_valuation() -> dict:
    return {
        "pe_ttm": None, "pb": None, "total_mv": None, "circ_mv": None,
        "dv_ratio": None, "turnover_rate": None, "source": None,
    }


def fetch_valuation(ts_code: str) -> dict:
    """获取估值数据（PE/PB/市值）。

    - A 股 (.SH/.SZ/.BJ): DB 优先 → tushare daily_basic
    - 港股 (.HK): Tencent 实时行情 pe（DB/tushare 港股数据缺失）
    """
    _, exchange = _parse_market(ts_code)
    if exchange == "HK":
        return _fetch_valuation_hk(ts_code)
    try:
        import psycopg
        from psycopg.rows import dict_row
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                       """SELECT pe_ttm, pb, total_mv, circ_mv, dv_ratio, turnover_rate
                       , trade_date
                       FROM stock_daily_basic
                       WHERE ts_code = %s
                       ORDER BY trade_date DESC LIMIT 1""",
                    (ts_code,),
                )
                row = cur.fetchone()
                if row:
                    result = {
                        "trade_date": row.get("trade_date"),
                        "pe_ttm": row.get("pe_ttm"),
                        "pb": row.get("pb"),
                        "total_mv": row.get("total_mv"),
                        "circ_mv": row.get("circ_mv"),
                        "dv_ratio": row.get("dv_ratio"),
                        "turnover_rate": row.get("turnover_rate"),
                        "source": "db",
                    }
                    # 如果 DB 缺少 turnover_rate，从 tushare 补充
                    if result.get("turnover_rate") is None:
                        result = _fill_turnover_from_tushare(ts_code, result)
                    return result
    except Exception as e:
        logger.warning(f"DB valuation failed: {e}")

    # fallback tushare daily_basic
    try:
        raw = call_tushare("daily_basic", ts_code=ts_code, start_date=(datetime.now() - timedelta(days=5)).strftime("%Y%m%d"),
                           end_date=datetime.now().strftime("%Y%m%d"))
        if raw:
            row = raw[0]
            return {
                "trade_date": row.get("trade_date"),
                "pe_ttm": row.get("pe_ttm"),
                "pb": row.get("pb"),
                "total_mv": row.get("total_mv"),
                "circ_mv": row.get("circ_mv"),
                "dv_ratio": row.get("dv_ratio"),
                "turnover_rate": row.get("turnover_rate"),
                "source": "tushare",
            }
    except Exception as e:
        logger.warning(f"tushare valuation failed: {e}")

    return {"pe_ttm": None, "pb": None, "total_mv": None, "circ_mv": None, "dv_ratio": None, "turnover_rate": None, "source": None}


# ── 基本面 ──────────────────────────────────────────


def fetch_financials(ts_code: str) -> list[dict]:
    """获取最近几期的营收和净利润数据。"""
    try:
        raw = call_tushare("income", ts_code=ts_code, start_date=(datetime.now() - timedelta(days=730)).strftime("%Y%m%d"),
                           end_date=datetime.now().strftime("%Y%m%d"))
        if not raw:
            return []
        seen = set()
        result = []
        for r in raw:
            end_date = r.get("end_date", "")
            if end_date not in seen:
                seen.add(end_date)
                result.append({
                    "end_date": end_date,
                    "revenue": float(r.get("revenue", 0) or 0),
                    "n_income": float(r.get("n_income", 0) or 0),
                })
        result.sort(key=lambda x: x["end_date"], reverse=True)
        return result[:6]  # 最近6期
    except Exception as e:
        logger.warning(f"tushare income failed: {e}")
        return []


def fetch_roa_roe(ts_code: str) -> dict:
    """获取近三年每期 ROE（用于财报表逐期填充）。"""
    try:
        raw = call_tushare("fina_indicator", ts_code=ts_code, start_date=(datetime.now() - timedelta(days=365 * 3)).strftime("%Y%m%d"),
                           end_date=datetime.now().strftime("%Y%m%d"))
        if raw:
            roe_data: dict[str, float] = {}
            for r in sorted(raw, key=lambda x: str(x.get("end_date", "")), reverse=True):
                end_date = str(r.get("end_date", ""))
                if len(end_date) < 7:
                    continue
                period_key = end_date[:7]
                if period_key in roe_data:
                    continue
                roe = r.get("roe")
                if roe in (None, ""):
                    continue
                try:
                    roe_data[period_key] = float(roe)
                except (TypeError, ValueError):
                    continue
            return roe_data
    except Exception as e:
        logger.warning(f"fina_indicator failed: {e}")
    return {}


# ── 机构观点（研报） ────────────────────────────────


def fetch_ratings(ts_code: str) -> list[dict]:
    """获取券商研报评级。"""
    try:
        raw = call_tushare("report_rc", ts_code=ts_code, start_date=(datetime.now() - timedelta(days=180)).strftime("%Y%m%d"),
                           end_date=datetime.now().strftime("%Y%m%d"))
        if raw:
            seen = set()
            results = []
            for r in raw:
                rating = r.get("rating")
                if rating in ("无", "", None):
                    continue
                key = (
                    r.get("org_name", ""),
                    r.get("title", ""),
                    str(rating),
                    str(r.get("report_date", "")),
                    str(r.get("target_price", "")),
                )
                if key in seen:
                    continue
                seen.add(key)
                results.append({
                    "title": r.get("title", ""),
                    "rating": rating,
                    "rating_zh": r.get("rating_zh", ""),
                    "org_name": r.get("org_name", ""),
                    "report_date": r.get("report_date", ""),
                    "target_price": r.get("target_price", ""),
                    "e_content": r.get("e_content", ""),
                })
            return results[:10]
    except Exception as e:
        logger.warning(f"report_rc failed: {e}")
    return []


# ── 股票基本信息 ─────────────────────────────────────


def fetch_stock_info(ts_code: str) -> dict:
    """获取股票名称、行业等。"""
    try:
        raw = call_tushare("stock_basic", ts_code=ts_code)
        if raw:
            r = raw[0]
            return {
                "name": r.get("name", ""),
                "industry": r.get("industry", ""),
                "area": r.get("area", ""),
                "market": r.get("market", ""),
                "list_date": r.get("list_date", ""),
            }
    except Exception as e:
        logger.warning(f"stock_basic failed: {e}")

    # fallback: 从 DB 取名称
    try:
        import psycopg
        from psycopg.rows import dict_row
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT name FROM stock_basic WHERE ts_code = %s", (ts_code,))
                row = cur.fetchone()
                if row:
                    return {"name": row.get("name", ""), "industry": "", "area": "", "market": "", "list_date": ""}
    except Exception:
        pass

    return {"name": ts_code, "industry": "", "area": "", "market": "", "list_date": ""}


def fetch_historical_pe(ts_code: str) -> list[float]:
    """获取历史 PE 序列（PE-Band 分位分析用）。

    优先从 stock_daily_basic 查询（覆盖全市场日线估值数据），
    降级 tushare daily_basic 接口。
    """
    import psycopg
    from psycopg.rows import dict_row
    try:
        from skills.SupremeFormless.core.settings import get_db_url
        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT pe_ttm FROM stock_daily_basic
                       WHERE ts_code = %s AND pe_ttm IS NOT NULL AND pe_ttm > 0
                       ORDER BY trade_date DESC LIMIT 500""",
                    (ts_code,),
                )
                rows = cur.fetchall()
                if rows:
                    return [float(r["pe_ttm"]) for r in rows]
    except Exception as e:
        logger.debug(f"DB historical_pe failed: {e}")

    # fallback: tushare daily_basic（拉取最近1年的数据）
    try:
        from datetime import timedelta
        raw = call_tushare(
            "daily_basic",
            ts_code=ts_code,
            start_date=(datetime.now() - timedelta(days=400)).strftime("%Y%m%d"),
            end_date=datetime.now().strftime("%Y%m%d"),
        )
        if raw:
            pes = []
            for r in raw:
                v = r.get("pe_ttm")
                if v is not None:
                    try:
                        fv = float(v)
                        if fv > 0:
                            pes.append(fv)
                    except (TypeError, ValueError):
                        pass
            return pes
    except Exception as e:
        logger.debug(f"tushare historical_pe failed: {e}")
    return []


# ── 资金面（北向 / 两融） ──────────────────────────


def fetch_northbound(ts_code: str) -> dict:
    """获取北向资金持仓（如有）。"""
    try:
        # tushare 接口可能需要积分
        raw = call_tushare("moneyflow_hsgt", ts_code=ts_code, start_date=(datetime.now() - timedelta(days=5)).strftime("%Y%m%d"),
                           end_date=datetime.now().strftime("%Y%m%d"))
        if raw:
            return {"north_net_flow": float(raw[0].get("net_mf_amount", 0)), "source": "tushare"}
    except Exception:
        pass
    return {}
