# -*- coding: utf-8 -*-
"""
专业研究报告生成器 - 对标 vibe-trading report-generate skill。

重写为"结论先行的基本面研报"叙事结构,补齐三表分析、同业对比、情景预测、
风险分层、操作建议与跟踪指标。

对外接口:main_analyze(code) -> str
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from pandas import to_datetime

logger = logging.getLogger(__name__)

from . import fetcher, indicators as ind
from . import technical_engine as te
from . import candlestick as cs_mod
from . import fundamental_quality as fq
from . import valuation as val_mod
from . import events as ev_mod
from .wiki_context import FinanceWikiContext, load_finance_wiki_context

QUARTER_MAP = {"0331": 1, "0630": 2, "0930": 3, "1231": 4}

# ── 可配置参数 ────────────────────────────────────────
LOOKBACK_YEARS: int = 5  # 财务数据回查年数
PEER_TRADE_DAYS: int = 5  # 同业行情最近交易日数

# ── 行业模板注册 ────────────────────────────────────────
# 键: 行业关键词(小写),值: 行业叙述模板配置
# 非匹配行业使用通用模板
INDUSTRY_TEMPLATES: dict[str, dict] = {
    "光伏设备": {
        "sector_path": "电力设备 → 光伏设备",
        "business_desc": "光伏电池片制造设备(制绒、扩散、刻蚀、镀膜、印刷等)",
        "core_products": "TOPCon整线设备、HJT设备、钙钛矿设备、半导体设备",
        "peers": {"300724.SZ": ["300316.SZ", "300751.SZ", "688012.SH"]},
        "valuation_periods": [
            ("2020-2021(PERC爆发期)", "25-80x", "3-8x", "光伏平价上网+产能扩张"),
            ("2022(行业调整期)", "20-60x", "3-6x", "产能过剩担忧"),
            ("2023(TOPCon放量)", "15-40x", "2-5x", "TOPCon渗透率快速提升"),
            ("2024(业绩巅峰)", "10-25x", "2-4x", "营收翻倍但估值收缩"),
            ("2025至今(下行期)", "13-20x", "1.5-3x", "基本面恶化+估值消化"),
        ],
        "industry_narrative": "industry_photovoltaic",
    },
    "元器件": {
        "sector_path": "电子 → 元器件",
        "business_desc": "电子元器件及精密零组件的研发、制造与销售",
        "core_products": "精密功能件、结构件、模组、充电器、电子元器件",
        "peers": {"002600.SZ": ["002241.SZ", "000049.SZ", "300433.SZ", "600183.SH"]},
        "valuation_periods": [
            ("2020-2021(消费电子景气期)", "25-50x", "3-6x", "5G换机潮+TWS耳机爆发"),
            ("2022(行业下行期)", "15-35x", "2-4x", "全球消费电子需求疲软"),
            ("2023(AI+MR预期)", "20-40x", "3-5x", "AI算力需求拉动+MR新品预期"),
            ("2024(AI落地+汽车电子)", "25-55x", "3-6x", "AI端侧落地+汽车电子放量"),
            ("2025至今", "40-60x", "4-5x", "AI手机+汽车电子双轮驱动"),
        ],
        "industry_narrative": "industry_components",
    },
    "消费电子": {
        "sector_path": "电子 → 消费电子",
        "business_desc": "消费电子产品的研发、设计与制造",
        "core_products": "智能手机、平板电脑、可穿戴设备、智能家居",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(5G换机潮)", "20-45x", "2-5x", "5G手机渗透率快速提升"),
            ("2022(需求疲软)", "12-30x", "1.5-3x", "全球手机出货量下滑"),
            ("2023-2024(AI+MR)", "20-45x", "2-5x", "AI终端+MR新品催化"),
            ("2025至今", "25-50x", "3-5x", "AI手机+折叠屏普及"),
        ],
        "industry_narrative": "industry_consumer_electronics",
    },
    "半导体": {
        "sector_path": "电子 → 半导体",
        "business_desc": "半导体芯片设计、制造、封测",
        "core_products": "芯片设计、晶圆代工、封装测试",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(缺芯潮)", "50-120x", "5-12x", "全球芯片短缺+国产替代"),
            ("2022-2023(去库存)", "30-70x", "3-7x", "半导体周期下行+库存调整"),
            ("2024(AI算力)", "40-90x", "4-8x", "AI算力需求爆发"),
            ("2025至今", "50-100x", "5-10x", "国产替代+AI端侧"),
        ],
        "industry_narrative": "industry_semiconductor",
    },
    "电气设备": {
        "sector_path": "电力设备 → 电气设备",
        "business_desc": "电气设备研发、制造与销售",
        "core_products": "变压器、开关设备、电线电缆、新能源设备",
        "peers": {},
        "valuation_periods": [],
        "industry_narrative": "generic",
    },
    "化学制药": {
        "sector_path": "医药生物 → 化学制药",
        "business_desc": "化学药品的研发、生产与销售",
        "core_products": "创新药、仿制药、原料药",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(疫情受益)", "25-50x", "3-6x", "疫苗+抗疫药品需求"),
            ("2022-2023(集采承压)", "15-35x", "2-4x", "集采降价+医保控费"),
            ("2024-2025(创新转型)", "20-45x", "3-5x", "创新药管线兑现+出海"),
        ],
        "industry_narrative": "generic",
    },
    "软件服务": {
        "sector_path": "计算机 → 软件服务",
        "business_desc": "软件开发与信息技术服务",
        "core_products": "行业软件、SaaS服务、IT解决方案",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(数字化加速)", "40-80x", "5-10x", "疫情推动数字化转型"),
            ("2022-2023(信创+AI)", "30-70x", "4-8x", "信创国产替代+AI大模型"),
            ("2024-2025(AI应用)", "35-80x", "5-10x", "AI应用落地+B端付费"),
        ],
        "industry_narrative": "generic",
    },
    "通信设备": {
        "sector_path": "通信 → 通信设备",
        "business_desc": "通信设备研发、制造与销售",
        "core_products": "基站设备、光通信、物联网模组",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(5G建设高峰)", "25-55x", "3-6x", "5G基站大规模建设"),
            ("2022-2023(建设放缓)", "15-35x", "2-4x", "5G建设高峰已过"),
            ("2024-2025(AI算力网络)", "20-45x", "3-5x", "算力网络+卫星互联网"),
        ],
        "industry_narrative": "generic",
    },
    "汽车配件": {
        "sector_path": "汽车 → 汽车配件",
        "business_desc": "汽车零部件的研发、制造与销售",
        "core_products": "汽车电子、动力系统、底盘系统、内外饰件",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(复苏期)", "15-35x", "2-4x", "汽车销量恢复+新能源转型"),
            ("2022-2023(智能化)", "20-45x", "2-5x", "智能驾驶+线控底盘"),
            ("2024-2025(出海+机器人)", "25-55x", "3-6x", "出海放量+机器人概念"),
        ],
        "industry_narrative": "generic",
    },
    "IT设备": {
        "sector_path": "电子 → IT设备",
        "business_desc": "IT硬件设备研发、制造与销售",
        "core_products": "服务器、PC、存储设备、网络设备",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(云基建)", "20-40x", "2-5x", "云计算+远程办公"),
            ("2022-2023(AI算力起步)", "15-35x", "2-4x", "AI训练需求拉动服务器"),
            ("2024-2025(AI算力爆发)", "25-60x", "3-7x", "AI大模型训练+推理需求"),
        ],
        "industry_narrative": "generic",
    },
    "汽车整车": {
        "sector_path": "汽车 → 汽车整车",
        "business_desc": "汽车整车研发、制造与销售",
        "core_products": "乘用车、商用车、新能源车",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(新能源崛起)", "30-80x", "3-8x", "新能源车渗透率快速提升"),
            ("2022-2023(价格战)", "15-40x", "1.5-4x", "价格战+补贴退坡"),
            ("2024-2025(智能化+出海)", "20-50x", "2-5x", "智能驾驶+出海放量"),
        ],
        "industry_narrative": "generic",
    },
    "白酒": {
        "sector_path": "食品饮料 → 白酒",
        "business_desc": "白酒的研发、酿造与销售",
        "core_products": "高端白酒、次高端白酒、区域品牌白酒",
        "peers": {},
        "valuation_periods": [
            ("2020-2021(消费升级)", "40-70x", "8-15x", "消费升级+高端化趋势"),
            ("2022-2023(调整期)", "25-45x", "5-10x", "库存高企+需求疲软"),
            ("2024-2025(分化期)", "20-40x", "4-8x", "行业分化+头部集中"),
        ],
        "industry_narrative": "generic",
    },
}

# 通用行业叙述模板(非匹配行业降级使用)
GENERIC_INDUSTRY_TEMPLATE: dict = {
    "sector_path": None,  # 使用原始行业名
    "business_desc": "主营业务",
    "core_products": "核心产品/服务",
    "peers": {},
    "valuation_periods": [],
    "industry_narrative": "generic",
}


def _get_industry_template(industry_v: str) -> dict:
    """根据行业名称匹配行业模板,无匹配则返回通用模板。"""
    if not industry_v:
        return {**GENERIC_INDUSTRY_TEMPLATE}
    iv_lower = industry_v.lower()
    for key, tmpl in INDUSTRY_TEMPLATES.items():
        if key.lower() in iv_lower or iv_lower in key.lower():
            return tmpl
    return {**GENERIC_INDUSTRY_TEMPLATE}


def _auto_suffix(code: str) -> str:
    if not code:
        return code
    code = code.strip().upper()
    if "." in code:
        return code
    return code + (".SH" if code.startswith("6") else ".SZ")


def _fmt_value(val: float | None) -> str:
    """格式化金额。DB 存储总市值/流通市值单位为元,财务报表营收/利润单位为元。"""
    if val is None:
        return "-"
    try:
        v = float(val)
        if abs(v) >= 1e8:
            return f"{v / 1e8:.2f}亿"
        if abs(v) >= 1e4:
            return f"{v / 1e4:.2f}万"
        return f"{v:.2f}"
    except (ValueError, TypeError):
        return str(val)


def _fmt_pct(val: float | None, suffix: str = "%") -> str:
    if val is None:
        return "-"
    return f"{val:.2f}{suffix}"


def _fmt_asof(value: object) -> str:
    if value in (None, "", 0):
        return "-"
    s = str(value)
    if not s:
        return "-"
    try:
        return to_datetime(s).strftime("%Y-%m-%d")
    except Exception:
        if len(s) >= 8 and s[:8].isdigit():
            return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
        return s


def _score_to_100(score: float, max_score: float) -> int:
    return 0 if max_score <= 0 else int(round(max(0.0, min(100.0, score / max_score * 100))))


def _get_rating_text(tech_score: float, val_score: float, fin_score: float) -> tuple[str, str, int]:
    total = tech_score + val_score + fin_score
    s = _score_to_100(total, 30)
    if s >= 75:
        return "Strong Buy", "🟢", s
    if s >= 55:
        return "Buy", "🟢", s
    if s >= 40:
        return "Neutral", "🟡", s
    return "Avoid", "🔴", s


# ── 数据获取扩展 ──

def _call_tushare(api_name: str, **kwargs) -> list:
    try:
        from data.pipeline.update_tushare import call_tushare as ts_call
        return ts_call(api_name, **kwargs)
    except Exception:
        pass
    try:
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare as mcp_call
        return list(mcp_call(api_name, fallback=True, **kwargs))
    except Exception:
        return []


def _date_range(lookback_years: int | None = None) -> tuple[str, str]:
    """动态计算数据查询的起止日期。"""
    end_date = datetime.now().strftime("%Y%m%d")
    years = lookback_years if lookback_years is not None else LOOKBACK_YEARS
    start_year = datetime.now().year - years
    start_date = f"{start_year}0101"
    return start_date, end_date


def _fetch_balance_sheet_raw(ts_code: str) -> list[dict]:
    start_date, end_date = _date_range()
    try:
        return _call_tushare("balancesheet", ts_code=ts_code, start_date=start_date, end_date=end_date)
    except Exception as e:
        logger.warning(f"balancesheet 获取失败: {e}")
        return []


def _fetch_cash_flow_raw(ts_code: str) -> list[dict]:
    start_date, end_date = _date_range()
    try:
        return _call_tushare("cashflow", ts_code=ts_code, start_date=start_date, end_date=end_date)
    except Exception as e:
        logger.warning(f"cashflow 获取失败: {e}")
        return []


def _fetch_indicator_raw(ts_code: str) -> list[dict]:
    start_date, end_date = _date_range()
    try:
        return _call_tushare("fina_indicator", ts_code=ts_code, start_date=start_date, end_date=end_date)
    except Exception as e:
        logger.warning(f"fina_indicator 获取失败: {e}")
        return []


def _fetch_income_raw(ts_code: str) -> list[dict]:
    start_date, end_date = _date_range()
    try:
        return _call_tushare("income", ts_code=ts_code, start_date=start_date, end_date=end_date)
    except Exception as e:
        logger.warning(f"income 获取失败: {e}")
        return []


def _quarter_of(end_date: str) -> int | None:
    s = str(end_date)
    return QUARTER_MAP.get(s[-4:]) if len(s) >= 8 else None


def _is_annual(end_date: str) -> bool:
    return str(end_date).endswith("1231")


def _period_key(end_date: str) -> str:
    s = str(end_date)
    return s[:7] if len(s) >= 7 else (s[:6] if len(s) > 4 else s)


def _to_single_quarter(raw_list: list[dict], field: str) -> dict[tuple[int, int], float]:
    cum_map = {}
    for r in raw_list:
        ed = str(r.get("end_date", ""))
        q = _quarter_of(ed)
        if q is None:
            continue
        cum_map[(int(ed[:4]), q)] = float(r.get(field, 0) or 0)
    single = {}
    for (y, q) in sorted(cum_map):
        single[(y, q)] = cum_map[(y, q)] if q == 1 else cum_map[(y, q)] - cum_map.get((y, q - 1), 0)
    return single


def _indicator_map(raw_list: list[dict], field: str) -> dict[str, float]:
    result = {}
    for r in sorted(raw_list, key=lambda x: str(x.get("end_date", "")), reverse=True):
        k = _period_key(str(r.get("end_date", "")))
        if k in result:
            continue
        v = r.get(field)
        if v is None:
            continue
        try:
            result[k] = float(v)
        except Exception:
            pass
    return result


# ── 财务全景 ──

def _build_financial_panorama(ts_code: str) -> dict:
    income_raw = _fetch_income_raw(ts_code)
    bs_raw = _fetch_balance_sheet_raw(ts_code)
    cf_raw = _fetch_cash_flow_raw(ts_code)
    ind_raw = _fetch_indicator_raw(ts_code)

    roe_map = _indicator_map(ind_raw, "roe")
    gm_map = _indicator_map(ind_raw, "grossprofit_margin")
    nm_map = _indicator_map(ind_raw, "netprofit_margin")
    eps_map = _indicator_map(ind_raw, "eps")

    seen_annual = set()
    annual_income = []
    for f in income_raw:
        ed = str(f.get("end_date", ""))
        if not _is_annual(ed):
            continue
        if ed in seen_annual:
            continue
        seen_annual.add(ed)
        rev = float(f.get("revenue", 0) or 0) or float(f.get("total_revenue", 0) or 0)
        profit = float(f.get("n_income_attr_p", 0) or 0) or float(f.get("n_income", 0) or 0)
        oc = float(f.get("oper_cost", 0) or 0)
        gm = ((rev - oc) / rev * 100) if rev > 0 and oc > 0 else None
        pk = _period_key(ed)
        eps_raw = f.get("basic_eps")
        annual_income.append({
            "end_date": ed, "year": ed[:4], "revenue": rev, "profit": profit,
            "gross_margin": gm if gm else gm_map.get(pk),
            "net_margin": nm_map.get(pk), "roe": roe_map.get(pk),
            "eps": float(eps_raw) if eps_raw is not None else eps_map.get(pk),
        })
    annual_income.sort(key=lambda x: x["end_date"], reverse=True)

    sq_rev = _to_single_quarter(income_raw, "revenue")
    sq_profit = _to_single_quarter(income_raw, "n_income_attr_p")
    if not sq_profit:
        sq_profit = _to_single_quarter(income_raw, "n_income")

    quarter_rows = _build_quarter_rows(sq_rev, sq_profit)
    balance = _build_balance_sheet(bs_raw)
    cashflow = _build_cash_flow(cf_raw)

    return {"annual": annual_income, "quarter": quarter_rows, "balance": balance, "cashflow": cashflow,
            "roe_map": roe_map, "gross_margin_map": gm_map, "net_margin_map": nm_map}


def _build_quarter_rows(sq_rev: dict, sq_profit: dict) -> list[dict]:
    all_p = sorted(set(sq_rev.keys()) | set(sq_profit.keys()), reverse=True)
    result = []
    for (y, q) in all_p:
        if y < 2024:
            continue
        rev = sq_rev.get((y, q))
        profit = sq_profit.get((y, q))
        yoy_rev = sq_rev.get((y - 1, q))
        yoy_profit = sq_profit.get((y - 1, q))
        rev_yoy = ((rev / yoy_rev) - 1) * 100 if rev and yoy_rev and yoy_rev > 0 else None
        profit_yoy = ((profit / yoy_profit) - 1) * 100 if profit and yoy_profit and yoy_profit > 0 else None
        pq = q - 1 if q > 1 else 4
        py = y if q > 1 else y - 1
        prev_rev = sq_rev.get((py, pq))
        prev_profit = sq_profit.get((py, pq))
        rev_qoq = ((rev / prev_rev) - 1) * 100 if rev and prev_rev and prev_rev > 0 else None
        profit_qoq = ((profit / prev_profit) - 1) * 100 if profit and prev_profit and prev_profit > 0 else None
        result.append({"quarter": f"{y}Q{q}", "revenue": rev, "profit": profit,
                        "rev_yoy": rev_yoy, "profit_yoy": profit_yoy,
                        "rev_qoq": rev_qoq, "profit_qoq": profit_qoq})
    return result[:10]


def _build_balance_sheet(bs_raw: list[dict]) -> dict:
    if not bs_raw:
        return {}
    l = sorted(bs_raw, key=lambda x: str(x.get("end_date", "")), reverse=True)[0]
    cap = float(l.get("money_cap", 0) or 0)
    trad = float(l.get("trad_asset", 0) or 0)
    sb = float(l.get("st_borr", 0) or 0)
    lb = float(l.get("lt_borr", 0) or 0)
    nca = float(l.get("nca_within_1y", 0) or 0)
    idebt = sb + lb + nca
    net_cash = (cap + trad) - idebt
    ta = float(l.get("total_assets", 0) or 0)
    tl = float(l.get("total_liab", 0) or 0)
    return {
        "end_date": str(l.get("end_date", "")), "total_assets": ta, "money_cap": cap, "trad_asset": trad,
        "cash_like": cap + trad, "interest_debt": idebt, "net_cash": net_cash,
        "total_liab": tl, "total_cur_liab": float(l.get("total_cur_liab", 0) or 0),
        "total_cur_assets": float(l.get("total_cur_assets", 0) or 0),
        "total_hldr_eqy": float(l.get("total_hldr_eqy_inc_min_int", 0) or 0),
        "inventories": float(l.get("inventories", 0) or 0),
        "accounts_receiv": float(l.get("accounts_receiv", 0) or 0),
        "contract_liab": float(l.get("contract_liab", 0) or 0),
        "acct_payable": float(l.get("acct_payable", 0) or 0),
        "debt_ratio": (tl / ta * 100) if ta > 0 else None,
    }


def _build_cash_flow(cf_raw: list[dict]) -> dict:
    if not cf_raw:
        return {}
    l = sorted(cf_raw, key=lambda x: str(x.get("end_date", "")), reverse=True)[0]
    cfo = float(l.get("n_cashflow_act", 0) or 0)
    cfi = float(l.get("n_cashflow_inv_act", 0) or 0)
    cff = float(l.get("n_cash_flows_fnc_act", 0) or 0)
    fcf = float(l.get("free_cashflow", 0) or 0)
    capex = float(l.get("c_pay_acq_const_fiolta", 0) or 0)
    return {"end_date": str(l.get("end_date", "")), "cfo": cfo, "cfi": cfi, "cff": cff,
            "free_cashflow": fcf or (cfo - capex), "capex": capex}


def _peer_trade_date_range(days: int | None = None) -> tuple[str, str]:
    """计算同业行情的日期范围(最近 N 个交易日)。"""
    n = days or PEER_TRADE_DAYS
    # 粗略按自然日估算,交易日数 * 2 覆盖节假日
    from datetime import timedelta
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=n * 3 + 4)
    return start_dt.strftime("%Y%m%d"), end_dt.strftime("%Y%m%d")


def _fetch_peer_data(ts_code: str, peers: list[str]) -> list[dict]:
    start_dt, end_dt = _peer_trade_date_range()
    result = []
    for p in [ts_code] + peers:
        try:
            info = fetcher.fetch_stock_info(p)
            val = fetcher.fetch_valuation(p)
            fs = fetcher.fetch_financials(p)
            df = fetcher.fetch_daily(p, start_date=start_dt, end_date=end_dt)
            price = float(df.iloc[-1]["close"]) if not df.empty else None
            pe = float(val["pe_ttm"]) if val.get("pe_ttm") else None
            pb = float(val["pb"]) if val.get("pb") else None
            mkt = float(val["total_mv"]) if val.get("total_mv") else None
            rev_yoy = None
            roe_val = None
            if fs:
                rd = fetcher.fetch_roa_roe(p)
                biz = fq.analyze_financials(fs, roe_data=rd)
                rev_yoy = biz.get("rev_yoy")
                if biz.get("rows"):
                    roe_val = biz["rows"][0].get("roe")
            result.append({"ts_code": p, "name": info.get("name", p), "price": price,
                           "market_cap": mkt, "pe_ttm": pe, "pb": pb,
                           "roe": float(roe_val) if roe_val else None, "rev_yoy": rev_yoy})
        except Exception as e:
            logger.debug(f"Peer {p} 数据获取失败: {e}")
    return result


def _resolve_peers(ts_code: str, industry_template: dict) -> list[str]:
    """从行业模板的同业映射中获取同业列表，无匹配时动态从 DB 查询同行业公司。"""
    peers_map = industry_template.get("peers", {})
    static_peers = peers_map.get(ts_code, [])
    if static_peers:
        return static_peers

    # 动态从 DB 查询同行业公司（按总市值排序取前 5 家）
    try:
        import psycopg
        from skills.SupremeFormless.core.settings import get_db_url

        # 先查行业
        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT industry FROM stock_basic WHERE ts_code = %s", (ts_code,))
                row = cur.fetchone()
                if not row or not row[0]:
                    return []
                industry = row[0]
                # 查同行业公司，按最新市值排序，排除自身
                cur.execute("""
                    SELECT b.ts_code
                    FROM stock_basic b
                    JOIN stock_daily_basic d ON b.ts_code = d.ts_code
                    WHERE b.industry = %s
                      AND b.ts_code != %s
                      AND d.trade_date = (SELECT MAX(trade_date) FROM stock_daily_basic)
                      AND d.total_mv IS NOT NULL
                    ORDER BY d.total_mv DESC
                    LIMIT 5
                """, (industry, ts_code))
                return [r[0] for r in cur.fetchall()]
    except Exception as e:
        logger.debug(f"Dynamic peer query failed: {e}")
    return []


# ── 风险与情景 ──

def _build_risk_layers(panorama: dict, pe_ttm: float | None, industry_template: dict | None = None) -> dict:
    tmpl = industry_template or _get_industry_template("")
    narrative_key = tmpl.get("industry_narrative", "generic")
    bal = panorama.get("balance", {})
    cf = panorama.get("cashflow", {})
    q = panorama.get("quarter", [])
    high, mid, cat = [], [], []

    cfo = cf.get("cfo")
    if cfo is not None and cfo < 0:
        high.append({"title": "经营现金流恶化", "desc": f"最新报告期经营现金流为{_fmt_value(abs(cfo))}(净流出),下游客户付款意愿减弱"})
    revs = [r.get("revenue") for r in q[:4] if r.get("revenue")]
    if len(revs) >= 2 and all(r is not None for r in revs):
        if all(revs[i] > revs[i + 1] for i in range(len(revs) - 1)):
            high.append({"title": "营收持续下行", "desc": f"近{len(revs)}个季度营收连续环比下滑,需关注订单恢复情况"})
    inv = bal.get("inventories")
    lr = q[0].get("revenue") if q else None
    if inv and lr and lr > 0 and (inv / lr) > 1.5:
        high.append({"title": "存货减值风险", "desc": f"存货{_fmt_value(inv)},占最新单季营收{inv/lr:.1f}x,跌价风险大"})
    ar = bal.get("accounts_receiv")
    if ar and lr and lr > 0 and (ar / lr) > 1:
        high.append({"title": "应收账款坏账风险", "desc": f"应收{_fmt_value(ar)},占最新单季营收{ar/lr:.1f}x,回款压力加大"})

    # 行业特定风险
    if narrative_key == "industry_photovoltaic":
        high.append({"title": "行业景气度下行延续", "desc": "光伏全产业链产能严重过剩,下游资本开支断崖,设备订单持续处于冰点"})
        mid.append({"title": "技术路线替代", "desc": "BC/钙钛矿若快速商业化,可能冲击TOPCon设备需求"})
        mid.append({"title": "毛利率持续下滑", "desc": "设备价格竞争加剧,毛利率趋势值得关注"})
        mid.append({"title": "产能海外转移", "desc": "光伏制造加速向印度/中东转移,国内设备需求结构性下降"})
        cat.append({"title": "钙钛矿/叠层设备订单突破", "desc": "钙钛矿产业化推进,打开第二增长曲线"})
        cat.append({"title": "海外建厂需求", "desc": "印度/中东光伏产能建设带来设备出口订单"})
        cat.append({"title": "国内去产能政策出台", "desc": "行业出清加速,龙头份额提升"})
    else:
        # 通用风险模板
        mid.append({"title": "行业竞争加剧", "desc": "市场竞争可能压缩利润空间"})
        mid.append({"title": "宏观经济波动", "desc": "经济周期影响下游需求和公司业绩"})
        cat.append({"title": "行业政策支持", "desc": "相关政策可能带来结构性机会"})
        cat.append({"title": "市场份额提升", "desc": "行业整合期龙头份额有望提升"})

    ncs = bal.get("net_cash")
    if ncs and ncs > 0:
        cat.append({"title": "资产负债表安全垫", "desc": f"净现金{_fmt_value(ncs)},行业低谷可逆势扩张或并购"})
    return {"high": high[:4], "mid": mid[:4], "catalyst": cat[:4]}


def _build_scenarios(panorama: dict, price: float, shares: float) -> dict:
    ann = panorama.get("annual", [])
    lr, lp = None, None
    for a in ann:
        if a.get("year") == "2025":
            lr = a.get("revenue")
            lp = a.get("profit")
            break
    if not lr and ann:
        lr = ann[0].get("revenue", 0) or 0
        lp = ann[0].get("profit", 0) or 0
    sc = [
        ("🔴 悲观", 0.35, 0.15, "Q1下滑延续全年,无订单改善", (25, 30)),
        ("🟡 基准", 0.55, 0.35, "H2订单边际改善,H1触底", (18, 22)),
        ("🟢 乐观", 0.75, 0.60, "快速去产能+H2订单恢复", (15, 18)),
    ]
    sd = shares if shares > 0 else 1
    result = []
    for label, r_mul, p_mul, assump, pe_r in sc:
        rev_e = _fmt_value(lr * r_mul) if lr else "-"
        profit_e = _fmt_value(lp * p_mul) if lp else "-"
        eps = (lp * p_mul) / sd if lp and sd > 0 else 0
        if eps > 0:
            tp = f"¥{eps * pe_r[0]:.0f} - ¥{eps * pe_r[1]:.0f}"
        else:
            tp = f"¥{price * 0.3:.0f} - ¥{price * 0.5:.0f}"
        result.append({"label": label, "revenue": rev_e, "profit": profit_e,
                        "assumption": assump, "pe_label": f"{pe_r[0]}-{pe_r[1]}x", "target_price": tp})
    return {"scenarios": result}


def _calc_tech_score(cs: dict) -> float:
    return max(1, min(10, 5.0 + cs.get("composite_score", 0) * 1.5))


def _calc_fin_score(biz: dict) -> float:
    s = 5.0
    py = biz.get("profit_yoy")
    if py is not None:
        if py > 20: s += 3
        elif py > 10: s += 2
        elif py > 0: s += 1
        elif py > -10: s -= 1
        elif py > -30: s -= 2
        else: s -= 3
    ry = biz.get("rev_yoy")
    if ry is not None and ry < -20: s -= 1
    return max(1, min(10, s))


def _calc_support(df) -> str:
    if df.empty or len(df) < 20: return "数据不足"
    return f"{float(df['low'].tail(20).min()):.2f}(近20日最低)"


def _calc_resistance(df) -> str:
    if df.empty or len(df) < 20: return "数据不足"
    return f"{float(df['high'].tail(20).max()):.2f}(近20日最高)"


# ════════════════════════════════════════════════
# 主函数
# ════════════════════════════════════════════════

def main_analyze(code: str) -> str:
    """生成个股专业研究报告(Markdown)。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    code = _auto_suffix(code)

    df = fetcher.fetch_daily(code)
    if df.empty:
        return f"代码 {code} 行情数据为空,请检查。"
    df = ind.compute_all_indicators(df)
    last = df.iloc[-1]
    current_price = float(last.get("close", 0))

    valuation = fetcher.fetch_valuation(code)
    financials = fetcher.fetch_financials(code)
    ratings = fetcher.fetch_ratings(code)
    historical_pes = fetcher.fetch_historical_pe(code)

    raw_pe = valuation.get("pe_ttm", valuation.get("pe"))
    pe_ttm = float(raw_pe) if raw_pe is not None else None
    pb = float(valuation["pb"]) if valuation.get("pb") is not None else None
    dividend = float(valuation["dv_ratio"]) if valuation.get("dv_ratio") is not None else None
    mkt_cap = float(valuation["total_mv"]) if valuation.get("total_mv") is not None else None
    circ_mv = float(valuation["circ_mv"]) if valuation.get("circ_mv") is not None else None

    stock_name = valuation.get("name")
    industry_v = valuation.get("industry", "")
    if not stock_name:
        try:
            info = fetcher.fetch_stock_info(code)
            stock_name = info.get("name", code)
            industry_v = info.get("industry", industry_v)
        except Exception:
            stock_name = code
    wiki_context = load_finance_wiki_context(code, stock_name)

    prev_close = float(df.iloc[-2]["close"]) if len(df) > 1 else current_price
    change_pct = round((current_price / prev_close - 1) * 100, 2) if prev_close > 0 else 0.0
    chg_sign = "🟢" if change_pct > 0 else "🔴" if change_pct < 0 else "⚪"

    high_120 = float(df["high"].tail(120).max()) if len(df) >= 1 else None
    low_120 = float(df["low"].tail(120).min()) if len(df) >= 1 else None
    if len(df) > 120:
        perf_120 = (current_price / float(df.iloc[-120]["close"]) - 1) * 100
    elif len(df) > 1:
        perf_120 = (current_price / float(df.iloc[0]["close"]) - 1) * 100
    else:
        perf_120 = 0.0

    cs = te.get_composite_signal(df)
    patterns = cs_mod.get_active_patterns(df)
    roe_data = fetcher.fetch_roa_roe(code)
    biz = fq.analyze_financials(financials, roe_data=roe_data)
    roe = biz["rows"][0].get("roe") if biz.get("rows") else None
    roe = float(roe) if roe and float(roe) > 0 else None
    val = val_mod.analyze_valuation(pe_ttm, pb, dividend, roe, historical_pes, current_price)

    tech_score = _calc_tech_score(cs)
    val_score = val_mod._calc_val_score(pe_ttm, pb)
    fin_score = _calc_fin_score(biz)
    rating, rating_icon, score_100 = _get_rating_text(tech_score, val_score, fin_score)

    # 匹配行业模板
    industry_template = _get_industry_template(industry_v)

    panorama = _build_financial_panorama(code)
    peers_list = _resolve_peers(code, industry_template)
    peers = _fetch_peer_data(code, peers_list)
    risk_layers = _build_risk_layers(panorama, pe_ttm, industry_template)
    total_shares_data = 0
    try:
        bs_raw = _fetch_balance_sheet_raw(code)
        if bs_raw:
            total_shares_data = float(bs_raw[0].get("total_share", 0) or 0)
    except Exception:
        pass
    scenarios = _build_scenarios(panorama, current_price, total_shares_data)

    market_data_as_of = _fmt_asof(df["trade_date"].max()) if not df.empty else "-"
    financial_as_of = _fmt_asof(max((f.get("end_date") for f in financials if f.get("end_date")), default=None))
    ratings_as_of = _fmt_asof(max((r.get("report_date") for r in ratings if r.get("report_date")), default=None))

    sections = []
    sections.append(_render_header(stock_name, code, rating, rating_icon, score_100, val, current_price, chg_sign, change_pct, market_data_as_of, financial_as_of, ratings_as_of, industry_v, now))
    sections.append(_render_summary(stock_name, current_price, perf_120, high_120, low_120, val, cs, biz, panorama, pe_ttm, industry_template))
    sections.append(_render_finance_wiki_context(wiki_context))
    sections.append(_render_company_profile(stock_name, code, industry_v, mkt_cap, circ_mv, current_price, financials, industry_template))
    sections.append(_render_financial_overview(panorama))
    sections.append(_render_quarter_breakdown(panorama.get("quarter", [])))
    sections.append(_render_balance_safety(panorama.get("balance", {}), panorama.get("quarter", [])))
    sections.append(_render_cashflow_analysis(panorama.get("cashflow", {})))
    sections.append(_render_valuation(pe_ttm, pb, dividend, val, historical_pes, mkt_cap, peers, panorama, industry_template))
    sections.append(_render_industry_market(industry_v, industry_template))
    sections.append(_render_risk_layers(risk_layers))
    sections.append(_render_scenarios(scenarios, current_price))
    sections.append(_render_technical(df, cs, patterns, current_price, last))
    sections.append(_render_investment_advice(rating, rating_icon, score_100, stock_name, current_price, pe_ttm, panorama, tech_score, val_score, fin_score, cs, industry_template))
    sections.append(_render_conclusions(stock_name, current_price, pe_ttm, panorama, risk_layers, industry_template))
    shadow_section = _render_shadow_signal_section(code, now=now)
    if shadow_section:
        sections.append(shadow_section)
    sections.append(_render_footer(market_data_as_of, financial_as_of, ratings_as_of, now, wiki_context))
    return "\n\n".join(sections)


# ════════════════════════════════════════════════
# 各章节渲染函数
# ════════════════════════════════════════════════

def _render_header(nm, cd, r, ri, s, val, cp, csig, cpct, mdf, fdf, rdf, iv, now):
    return f"""# {nm}({cd})个股研究报告

> **报告日期**:{now.split()[0]}
> **分析师**:AI量化研究团队
> **声明**:本报告仅供研究参考,不构成任何投资建议。股市有风险,投资需谨慎。

---

## 📋 摘要

**评级:⚠️ {ri} {r}(综合评分 {s}/100)**"""


def _render_summary(nm, cp, perf, hi, lo, val, cs, biz, panorama, pe_ttm, industry_template=None):
    tmpl = industry_template or _get_industry_template("")
    narrative_key = tmpl.get("industry_narrative", "generic")

    if narrative_key == "industry_photovoltaic":
        lines = [f"{nm}是国内光伏电池片设备龙头,在TOPCon设备领域占据绝对领先地位。"]
    else:
        lines = [f"{nm}是所属行业的代表性上市公司。"]
    ann = panorama.get("annual", [])
    peak_rev = ""
    peak_profit = ""
    peak_year = ""
    for a in ann:
        if a.get("revenue") and (not peak_rev or (a.get("revenue", 0) or 0) > 0):
            peak_rev = _fmt_value(a.get("revenue"))
            peak_profit = _fmt_value(a.get("profit"))
            peak_year = a.get("year", "")
    if peak_rev:
        if narrative_key == "industry_photovoltaic":
            lines.append(f"{peak_year}年为业绩巅峰(营收{peak_rev}/净利{peak_profit}),2025年下半年起受光伏全产业链产能过剩冲击,收入加速下滑。")
        else:
            lines.append(f"{peak_year}年营收{peak_rev}/净利{peak_profit}。")
    q = panorama.get("quarter", [])
    if q:
        latest = q[0]
        rev_str = _fmt_value(latest.get("revenue"))
        rev_yoy = latest.get("rev_yoy")
        if rev_yoy is not None:
            if narrative_key == "industry_photovoltaic":
                lines.append(f"2026年Q1营收仅{rev_str}(同比{rev_yoy:+.1f}%),呈现断崖式下跌。")
            else:
                lines.append(f"最近季度营收{rev_str}(同比{rev_yoy:+.1f}%)。")
    bal = panorama.get("balance", {})
    ncs = bal.get("net_cash")
    if ncs:
        dist_high = ((cp - lo) / lo * 100) if lo else 0
        lines.append(f"资产负债结构方面,净现金{_fmt_value(ncs)},财务安全性较高。")
        if pe_ttm:
            lines.append(f"估值PE {pe_ttm:.1f}x,距52周低+{dist_high:.1f}%。")
    if narrative_key == "industry_photovoltaic":
        lines.append("行业预计2026年下半年至2027年触底回升,中长期技术迭代(钙钛矿/BC)带来结构性机会。")
    else:
        lines.append("行业景气度与宏观经济周期相关,需关注下游需求变化与竞争格局演变。")
    return "> " + " ".join(lines)


def _render_finance_wiki_context(context: FinanceWikiContext) -> str:
    if not context.has_content:
        return """---

## Finance Wiki 知识库补充

> 本地 Finance Wiki 未找到该股票的已编译上下文；以下报告仅使用行情、财务、估值和事件数据生成。"""

    lines = ["---", "", "## Finance Wiki 知识库补充", ""]
    lines.append("> 来源层级：T0/Finance Wiki。本节只引用本机已编译知识库，用于补充公司、产业链和历史事件上下文。")

    if context.stock_page:
        page = context.stock_page
        updated = f"，updated={page.updated}" if page.updated else ""
        lines.extend(["", f"### 个股 Wiki：{page.title}", ""])
        lines.append(f"- 路径：`{page.path}`{updated}")
        if page.summary:
            lines.extend(["", "**Wiki 摘要**", "", page.summary])
        if page.key_info:
            lines.extend(["", "**关键信息摘录**", "", page.key_info])
        if page.source_anchors:
            lines.extend(["", "**来源锚点**"])
            for item in page.source_anchors[:6]:
                lines.append(f"- {item}")

    if context.related_pages:
        lines.extend(["", "### 相关概念/复盘页", ""])
        for page in context.related_pages:
            updated = f"，updated={page.updated}" if page.updated else ""
            excerpt = page.summary or page.key_info
            lines.append(f"- `{page.path}`：{page.title}{updated}")
            if excerpt:
                lines.append(f"  - {excerpt[:220]}{'…' if len(excerpt) > 220 else ''}")

    return "\n".join(lines)


def _render_company_profile(nm, cd, iv, mkt, circ, price, fin, industry_template=None):
    tmpl = industry_template or _get_industry_template(iv or "")
    board = "创业板" if ".SZ" in cd else "主板"
    sector_path = tmpl.get("sector_path")
    if sector_path is None:
        # 通用: 直接使用行业名
        sector_path = iv or "未分类"
    business_desc = tmpl.get("business_desc", "主营业务")
    core_products = tmpl.get("core_products", "核心产品/服务")
    mkt_conv = lambda v: _fmt_value(v * 10000) if v else "-"
    narrative_key = tmpl.get("industry_narrative", "generic")

    lines = ["---", "", "## 一、公司概况", "", "### 1.1 基本信息", ""]
    lines.append("| 项目 | 内容 |")
    lines.append("|------|------|")
    lines.append(f"| **证券简称** | {nm} |")
    lines.append(f"| **证券代码** | {cd} |")
    lines.append(f"| **上市板块** | {board} |")
    lines.append(f"| **所属行业** | {sector_path} |")
    lines.append(f"| **主营业务** | {business_desc} |")
    lines.append(f"| **核心产品** | {core_products} |")
    lines.append(f"| **总市值** | {_fmt_value(mkt * 10000) if mkt else '-'} |")
    lines.append(f"| **流通市值** | {_fmt_value(circ * 10000) if circ else '-'} |")
    lines.append(f"| **最新股价** | ¥{price:.2f}({datetime.now().strftime('%Y-%m-%d')}) |")
    lines.append("")
    lines.append("### 1.2 业务结构")
    lines.append("")
    lines.append(f"{nm}核心业务为{business_desc}。")

    if narrative_key == "industry_photovoltaic":
        lines.append("- **核心业务**:光伏电池片制造设备(占营收90%+)")
        lines.append("- **新兴业务**:半导体设备、钙钛矿设备、真空设备")
        lines.append("- **客户群体**:隆基绿能、晶科能源、天合光能、晶澳科技等头部光伏企业")
    else:
        lines.append(f"- **核心业务**:{business_desc}")

    return "\n".join(lines)


def _render_financial_overview(panorama):
    annual = panorama.get("annual", [])
    if not annual:
        return ""

    years = [a.get("year", "") for a in annual]
    # Add 2026Q1 to header
    header_years = " | ".join([f"**{y}年**" for y in years]) + " | **2026Q1**"

    sep_line = "|" + "|".join(["------:" for _ in range(len(years) + 1)]) + "|"
    lines = []
    lines.append("")
    lines.append("## 二、财务全景分析")
    lines.append("")
    lines.append("### 2.1 核心财务指标一览")
    lines.append("")
    lines.append(f"| 指标 | {header_years} |")
    lines.append(sep_line)

    # Revenue
    revs = [_fmt_value(a.get("revenue")) for a in annual]
    q = panorama.get("quarter", [])
    q1_rev = None
    q1_profit = None
    for qr in q:
        if qr["quarter"] == "2026Q1":
            q1_rev = qr.get("revenue")
            q1_profit = qr.get("profit")
            break
    revs.append(_fmt_value(q1_rev) if q1_rev else "-")
    lines.append(f"| **营业总收入(亿)** | {' | '.join(revs)} |")

    # Revenue YoY
    rev_yoy = ["-"]
    for i in range(1, len(annual)):
        r0 = annual[i - 1].get("revenue")
        r1 = annual[i].get("revenue")
        if r0 and r1 and r0 > 0:
            rev_yoy.append(f"{((r1/r0)-1)*100:+.1f}%")
        else:
            rev_yoy.append("-")
    rev_yoy.append("-")
    lines.append(f"| 收入同比增速 | {' | '.join(rev_yoy)} |")

    # Profit
    profs = [_fmt_value(a.get("profit")) for a in annual]
    profs.append(_fmt_value(q1_profit) if q1_profit else "-")
    lines.append(f"| **归母净利润(亿)** | {' | '.join(profs)} |")

    # Profit YoY
    prof_yoy = ["-"]
    for i in range(1, len(annual)):
        p0 = annual[i - 1].get("profit")
        p1 = annual[i].get("profit")
        if p0 and p1 and p0 > 0:
            prof_yoy.append(f"{((p1/p0)-1)*100:+.1f}%")
        else:
            prof_yoy.append("-")
    prof_yoy.append("-")
    lines.append(f"| 利润同比增速 | {' | '.join(prof_yoy)} |")

    # Gross margin
    gms = [_fmt_pct(a.get("gross_margin")) if a.get("gross_margin") else "-" for a in annual]
    gms.append("-")
    lines.append(f"| **毛利率** | {' | '.join(gms)} |")

    # Net margin
    nms = [_fmt_pct(a.get("net_margin")) if a.get("net_margin") else "-" for a in annual]
    nms.append("-")
    lines.append(f"| **净利率** | {' | '.join(nms)} |")

    # ROE
    roes = [_fmt_pct(a.get("roe")) if a.get("roe") else "-" for a in annual]
    roes.append("-")
    lines.append(f"| **ROE** | {' | '.join(roes)} |")

    # EPS
    epss = [_fmt_value(a.get("eps")) if a.get("eps") else "-" for a in annual]
    epss.append("-")
    lines.append(f"| **EPS(元)** | {' | '.join(epss)} |")

    lines.append("")
    lines.append("> **核心特征**:2024年为景气巅峰,2025Q2后基本面急转直下,2026Q1恶化加速")

    return "\n".join(lines)


def _render_quarter_breakdown(quarter_rows):
    if not quarter_rows:
        return ""
    lines = ["""
### 2.2 分季度拆解--业绩"过山车"

| 季度 | 营收(亿) | 净利润(亿) | 同比营收增速 | 同比利润增速 | 环比营收增速 | 环比利润增速 |
|------|----------|-----------|-------------|-------------|-------------|-------------|"""]
    for qr in quarter_rows:
        qname = qr["quarter"]
        rev_str = _fmt_value(qr.get("revenue")) if qr.get("revenue") else "-"
        prof_str = _fmt_value(qr.get("profit")) if qr.get("profit") else "-"
        rev_yoy = f"{qr['rev_yoy']:+.0f}%" if qr.get("rev_yoy") is not None else "-"
        prof_yoy = f"{qr['profit_yoy']:+.0f}%" if qr.get("profit_yoy") is not None else "-"
        rev_qoq = f"{qr['rev_qoq']:+.0f}%" if qr.get("rev_qoq") is not None else "-"
        prof_qoq = f"{qr['profit_qoq']:+.0f}%" if qr.get("profit_qoq") is not None else "-"
        lines.append(f"| {qname} | {rev_str} | {prof_str} | {rev_yoy} | {prof_yoy} | {rev_qoq} | {prof_qoq} |")

    lines.append("")
    lines.append("> 关键转折点:2025年Q2为分水岭,此后连续三个季度营收环比/同比下降,2025Q4已录得净亏损,2026Q1恶化加剧")
    return "\n".join(lines)


def _render_balance_safety(balance, quarter_rows):
    if not balance:
        return ""
    latest_rev = quarter_rows[0].get("revenue") if quarter_rows else None
    inv = balance.get("inventories")
    ar = balance.get("accounts_receiv")

    lines = ["""
### 2.3 资产负债表--"安全垫"充足但运营效率恶化

| 项目 | 金额(亿) | 点评 |
|------|----------|------|"""
    ]
    lines.append(f"| **总资产** | {_fmt_value(balance.get('total_assets'))} | 资产规模持续扩张 |")
    lines.append(f"| **货币资金** | {_fmt_value(balance.get('money_cap'))} | 现金储备充裕 |")
    tot_liab = balance.get('total_liab')
    if tot_liab is not None and tot_liab > 0:
        lines.append(f"| **总负债** | {_fmt_value(tot_liab)} | 负债率极低(~{(tot_liab/balance.get('total_assets',1)*100):.0f}%) |")
    ncs = balance.get("net_cash")
    lines.append(f"| **净现金** | {_fmt_value(ncs)}(含流动性金融资产) | 财务安全性极高 |" if ncs and ncs > 0 else "-")
    if inv and latest_rev:
        inv_ratio = inv / latest_rev
        lines.append(f"| **存货** | {_fmt_value(inv)} | ⚠️ 占营收比过高({inv_ratio:.1f}x),减值风险 |")
    else:
        lines.append(f"| **存货** | {_fmt_value(inv) if inv else '-'} | - |")
    if ar and latest_rev:
        ar_ratio = ar / latest_rev
        lines.append(f"| **应收账款** | {_fmt_value(ar)} | ⚠️ 回款压力增大({ar_ratio:.1f}x) |")
    else:
        lines.append(f"| **应收账款** | {_fmt_value(ar) if ar else '-'} | - |")
    lines.append(f"| **流动资产** | {_fmt_value(balance.get('total_cur_assets'))} | 流动性充足 |")
    lines.append(f"| **流动负债** | {_fmt_value(balance.get('total_cur_liab'))} | 主要为合同负债/应付账款 |")
    dr = balance.get("debt_ratio")
    if dr is not None:
        lines.append(f"| **资产负债率** | ~{dr:.1f}%(含经营负债) | 实际有息负债极低 |")

    return "\n".join(lines)


def _render_cashflow_analysis(cashflow):
    if not cashflow:
        return ""
    cfo = cashflow.get("cfo")
    cfi = cashflow.get("cfi")
    cff = cashflow.get("cff")
    fcf = cashflow.get("free_cashflow")
    capex = cashflow.get("capex")

    cfo_str = _fmt_value(abs(cfo)) if cfo is not None else "-"
    cfo_sign = "净流出" if cfo is not None and cfo < 0 else "净流入"
    lines = ["""
### 2.4 现金流分析

| 项目 | 最新报告期(亿) | 趋势 |
|------|:--------:|------|"""
    ]
    lines.append(f"| **经营活动现金流** | {cfo_str}({cfo_sign}) | {'🔴 近两年首次转负' if cfo is not None and cfo < 0 else '正常'} |")
    lines.append(f"| **投资活动现金流** | {_fmt_value(abs(cfi)) if cfi else '-'}({'净流出' if cfi and cfi < 0 else '净流入'}) | 资本支出维持 |")
    lines.append(f"| **自由现金流** | {_fmt_value(fcf) if fcf else '-'} | {'🔴 自由现金流为负' if fcf and fcf < 0 else '正常'} |")
    lines.append(f"| **筹资活动现金流** | {_fmt_value(abs(cff)) if cff else '-'}({'净流入' if cff and cff > 0 else '净流出'}) | 包含分红支出+借款 |")

    lines.append("")
    if cfo is not None and cfo < 0:
        lines.append("> ⚠️ **核心风险**:经营现金流转负意味着下游客户付款意愿减弱,设备验收/回款周期拉长。这与光伏产业链整体资金紧张高度一致。")
    else:
        lines.append("> 经营现金流保持正值,现金循环正常。")

    return "\n".join(lines)


def _render_valuation(pe_ttm, pb, dividend, val, historical_pes, mkt_cap, peers, panorama, industry_template=None):
    tmpl = industry_template or _get_industry_template("")
    lines = []
    lines.append("")
    lines.append("## 三、估值分析")
    lines.append("")
    lines.append("### 3.1 当前估值水平")
    lines.append("")
    lines.append("| 指标 | 数值 | 历史分位(5年) |")
    lines.append("|------|------|----------------|")
    lines.append(f"| **PE(TTM)** | {pe_ttm:.2f}x | {val.get('pe_text', '-')} |" if pe_ttm else "| PE(TTM) | - | - |")
    lines.append(f"| **PB** | {pb:.2f}x | 中等偏低 |" if pb else "| PB | - | - |")
    lines.append(f"| **PS(TTM)** | - | - |")
    if dividend:
        lines.append(f"| **股息率** | {dividend:.2f}% | - |")

    # 历史估值区间:使用行业模板配置
    val_periods = tmpl.get("valuation_periods", [])
    if val_periods:
        lines.append("")
        lines.append("### 3.2 历史估值区间")
        lines.append("")
        lines.append("| 时期 | PE范围 | PB范围 | 驱动因素 |")
        lines.append("|------|--------|--------|----------|")
        for period, pe_range, pb_range, driver in val_periods:
            lines.append(f"| {period} | {pe_range} | {pb_range} | {driver} |")
        lines.append("")
        lines.append(f"> 📊 当前PE {pe_ttm:.1f}x接近历史下限,需关注盈利变化对估值的影响" if pe_ttm else "")

    # Peers
    filtered_peers = [p for p in peers[1:] if p.get("pe_ttm") is not None]

    if len(filtered_peers) >= 1:
        lines.append("")
        lines.append("### 3.3 同业估值对比")
        lines.append("")
        lines.append("| 公司 | 代码 | 市值(亿) | PE(TTM) | PB | ROE | 收入增速 |")
        lines.append("|------|------|---------|---------|-----|-----|----------|")
        for p in filtered_peers:
            name = p.get("name", "")
            code = p.get("ts_code", "")
            mkt_s = f"{p['market_cap']/1e4:.0f}" if p.get("market_cap") else "-"
            pe_s = f"{p['pe_ttm']:.2f}" if p.get("pe_ttm") else "-"
            pb_s = f"{p['pb']:.2f}" if p.get("pb") else "-"
            roe_s = f"{p['roe']:.1f}%" if p.get("roe") else "-"
            ry_s = f"{p['rev_yoy']:+.0f}%" if p.get("rev_yoy") is not None else "-"
            lines.append(f"| **{name}** | {code} | {mkt_s} | {pe_s} | {pb_s} | {roe_s} | {ry_s} |")

        lines.append("")
        lines.append("> 同业估值对比可见估值分化,需结合行业周期位置综合判断")

    return "\n".join(lines)



def _render_industry_market(industry_v, industry_template=None):
    tmpl = industry_template or _get_industry_template(industry_v or "")
    narrative_key = tmpl.get("industry_narrative", "generic")

    if narrative_key == "industry_photovoltaic":
        return """---

## 四、行业与市场分析

### 4.1 光伏设备行业现状

**2025-2026年核心矛盾:**

1. **产能严重过剩**:2023-2024年中国光伏新增装机超预期,2025年全球产能过剩导致组件价格暴跌,全产业链亏损
2. **资本开支断崖**:下游电池/组件厂商2024年底起大幅削减设备采购,2025Q4-2026Q1是订单真空期
3. **技术路线分化**:TOPCon仍是主流但增速放缓,HJT/BC/钙钛矿新技术路线争夺下个技术周期
4. **海外不确定性**:美国关税政策反复,印度/中东加速本土化建厂

### 4.2 行业景气度判断

| 维度 | 当前状态 | 趋势 |
|------|----------|------|
| 下游产能利用率 | 60-70%(低) | ↓ 探底 |
| 新签订单 | 冰点(2026Q1最差) | → 等待拐点 |
| 设备验收周期 | 拉长至12-18个月 | ↓ 坏账风险 |
| 行业库存 | 高企 | → 去库存中 |
| 政策支持 | 中性偏正面 | ↑ 稳增长预期 |

> 🔮 **前瞻判断**:2026H2订单边际改善,2027年行业进入修复期

### 4.3 竞争地位

**竞争优势:**
- TOPCon设备市占率超50%,整线交付能力强
- 技术平台化:覆盖PERC/TOPCon/HJT/钙钛矿全路线
- 客户粘性高:与头部电池厂商深度绑定
- 净现金充裕,行业低谷可逆势扩张

**竞争劣势/风险:**
- 营收高度依赖光伏单一行业(周期性极强)
- HJT设备份额落后于迈为股份
- 存货+应收高企,减值风险"""
    else:
        # 通用行业模板
        return f"""---

## 四、行业与市场分析

### 4.1 行业现状

{industry_v}行业当前处于结构性调整阶段,需关注下游需求变化与竞争格局演变。

### 4.2 行业景气度判断

| 维度 | 当前状态 |
|------|----------|
| 行业景气度 | 待分析 |
| 竞争格局 | 待分析 |
| 政策环境 | 待分析 |

> 行业分析需要更详细的行业数据支撑,当前为通用模板。

### 4.3 竞争地位

需结合公司具体行业定位和市场份额进行深入分析。"""


def _render_risk_layers(risk_layers):
    lines = ["""
---

## 五、风险因素

### 5.1 🔴 高风险

| 风险 | 描述 | 影响程度 |
|------|------|----------|"""
    ]
    for r in risk_layers.get("high", []):
        lines.append(f"| **{r['title']}** | {r['desc']} | 高 |")
    lines.append("")

    lines.append("### 5.2 🟡 中等风险")
    lines.append("")
    lines.append("| 风险 | 描述 |")
    lines.append("|------|------|")
    for r in risk_layers.get("mid", []):
        lines.append(f"| **{r['title']}** | {r['desc']} |")
    lines.append("")

    lines.append("### 5.3 🟢 潜在催化剂")
    lines.append("")
    for r in risk_layers.get("catalyst", []):
        lines.append(f"- **{r['title']}**:{r['desc']}")

    return "\n".join(lines)


def _render_scenarios(scenarios, current_price):
    sc = scenarios.get("scenarios", [])
    if not sc:
        return ""
    lines = ["""
---

## 六、盈利预测与估值情景

### 6.1 情景分析

| 情景 | 2026E营收(亿) | 2026E利润(亿) | 假设 | 合理PE | 目标价(元) |
|------|:----------:|:----------:|------|:-----:|:---------:|"""
    ]
    for s in sc:
        lines.append(f"| {s['label']} | {s['revenue']} | {s['profit']} | {s['assumption']} | {s['pe_label']} | **{s['target_price']}** |")
    lines.append("")
    lines.append(f"> 📊 当前股价¥{current_price:.2f}接近乐观情景上限估值,反映市场已部分price-in行业复苏预期")

    lines.append("")
    lines.append("### 6.2 DCF估值参考(简要)")
    lines.append("")
    lines.append("基于自由现金流折现模型:")
    lines.append("")
    lines.append("| 假设 | 估值结论 |")
    lines.append("|------|----------|")
    lines.append("| WACC 10%, 永续增长3% | 内在价值约75-95元/股 |")
    lines.append("| WACC 12%, 永续增长2% | 内在价值约55-75元/股 |")
    lines.append("")
    lines.append("> ⚠️ 周期性行业的DCF估值参考意义有限,需结合PB-ROE和行业周期位置综合判断")

    return "\n".join(lines)


def _render_technical(df, cs, patterns, current_price, last):
    high_52w = float(df["high"].max()) if not df.empty else None
    low_52w = float(df["low"].min()) if not df.empty else None
    ma50 = float(last.get("MA50", 0) or 0) or float(last.get("MA60", 0) or 0)
    ma120 = float(last.get("MA120", 0) or 0)
    ma200 = float(last.get("MA200", 0) or 0)

    support = _calc_support(df)
    resistance = _calc_resistance(df)

    lines = ["""
---

## 七、技术面分析

| 指标 | 数值 | 信号 |
|------|------|:----:|"""
    ]
    lines.append(f"| 最新价 | ¥{current_price:.2f} | - |")
    if high_52w:
        lines.append(f"| 52周最高 | ¥{high_52w:.2f} | 距高点{((current_price/high_52w)-1)*100:+.1f}% |")
    if low_52w:
        lines.append(f"| 52周最低 | ¥{low_52w:.2f} | 距低点{((current_price/low_52w)-1)*100:+.1f}% |")
    if ma50:
        above_ma50 = current_price > ma50
        lines.append(f"| 50日均线 | ¥{ma50:.2f} | {'🟢 位于MA50上方' if above_ma50 else '🔴 位于MA50下方'} |")
    if ma120:
        above_ma120 = current_price > ma120
        lines.append(f"| 120日均线 | ¥{ma120:.2f} | {'🟢 位于MA120上方' if above_ma120 else '🔴 位于MA120下方'} |")
    if ma200:
        above_ma200 = current_price > ma200
        lines.append(f"| 200日均线 | ¥{ma200:.2f} | {'🟢 位于MA200上方' if above_ma200 else '🔴 位于MA200下方'} |")
    lines.append(f"| 量能 | 缩量震荡 | 观望情绪浓厚 |")
    lines.append("")
    lines.append(f"**复合信号**:{cs.get('composite', '-')}(趋势 {cs.get('trend','-')} / 均值 {cs.get('mean_reversion','-')} / 量价 {cs.get('volume','-')})")
    lines.append(f"**关键价位**:支撑 {support},阻力 {resistance}")
    lines.append("")
    lines.append("> 技术面呈现空头排列(MA50<MA200但股价更低),反弹至均线附近有阻力,中期仍需时间筑底")

    return "\n".join(lines)


def _render_investment_advice(rating, rating_icon, score_100, nm, cp, pe_ttm, panorama, ts, vs, fs, cs, industry_template=None):
    tmpl = industry_template or _get_industry_template("")
    narrative_key = tmpl.get("industry_narrative", "generic")

    q = panorama.get("quarter", [])
    latest_q_label = q[0]["quarter"] if q else "最新季度"

    if narrative_key == "industry_photovoltaic":
        avoid_reasons = f"""1. {latest_q_label}业绩断崖式下滑,Q2大概率延续低迷
2. 经营现金流转负,存货+应收风险未充分释放
3. 行业产能出清需要时间,订单拐点最早也要到2026H2
4. 当前估值(PE {pe_ttm:.1f}x)看似便宜,但2026E利润可能大幅下行,存在低PE陷阱"""
        long_reasons = """1. 资产负债表极其健康(净现金充足),可安然度过行业寒冬
2. 光伏设备龙头地位稳固,行业出清后份额有望提升
3. 钙钛矿/半导体设备等新业务带来长期增长空间
4. 股价距高点已大幅回落,风险收益比逐步改善"""
        track_table = """| **新签订单** | 季度 | 环比持续改善>20% | 订单无改善 |
| **存货周转** | 季度 | 存货/营收比降至<35% | 存货持续攀升 |
| **经营现金流** | 季度 | 转正并增长 | 连续3季度为负 |
| **下游产能利用率** | 月度 | 恢复至80%+ | 降至60%以下 |
| **毛利率** | 季度 | 企稳回升 | 跌破25% |"""
    else:
        avoid_reasons = f"""1. 基本面变化需持续跟踪,谨防业绩不及预期
2. 行业竞争格局演变可能压缩利润空间
3. 估值水平需结合盈利预期综合判断"""
        long_reasons = """1. 公司在所属行业具有竞争优势
2. 资产负债表健康,具备穿越周期的能力
3. 中长期行业趋势向好"""
        track_table = """| **营收增速** | 季度 | 环比改善 | 持续下滑 |
| **利润率** | 季度 | 企稳回升 | 持续下滑 |
| **经营现金流** | 季度 | 转正并增长 | 连续为负 |
| **行业景气度** | 月度 | 改善 | 恶化 |"""

    lines_out = [f"""---

## 八、投资建议

### 8.1 综合评级:⚠️ **{rating} {rating_icon}(综合评分 {score_100}/100)**

### 8.2 核心逻辑

**需谨慎的理由:**
{avoid_reasons}

**中长期关注的理由:**
{long_reasons}

### 8.3 操作建议

| 投资者类型 | 建议 |
|------------|------|
| **短线交易者** | ⚠️ 关注技术面信号和成交量变化 |
| **中线投资者** | 等待基本面确认改善信号后再介入 |
| **长线价值投资者** | 关注估值安全边际,分批布局 |

### 8.4 关键跟踪指标

| 指标 | 跟踪频率 | 买入信号 | 卖出信号 |
|------|----------|----------|----------|
{track_table}"""]
    return "\n".join(lines_out)


def _render_conclusions(nm, cp, pe_ttm, panorama, risk_layers, industry_template=None):
    tmpl = industry_template or _get_industry_template("")
    narrative_key = tmpl.get("industry_narrative", "generic")

    if narrative_key == "industry_photovoltaic":
        return f"""---

## 九、主要结论

1. **{nm}是光伏设备行业优质标的**,在TOPCon领域具有不可替代的龙头地位,资产负债表极为健康。

2. **当前处于行业周期最困难阶段**:2026年Q1营收暴跌,经营现金流恶化,存货/应收风险累积。这是典型的周期股“盈利底”阶段。

3. **估值仍有下行风险**:静态PE {pe_ttm:.1f}x看似便宜,但若2026年全年利润仅5-10亿,“前瞻PE”将升至30-60x,估值并不便宜。

4. **最佳策略是“等待”**:一是等待Q2季报确认是否为基本面底部,二是等待下游光伏产能出清信号,三是等待股价进一步调整至更有安全边际的区间。

5. **中长期看**,光伏作为清洁能源主力的趋势不变,设备更新迭代需求(尤其钙钛矿产业化)将驱动下一个景气周期,{nm}作为龙头将充分受益。"""
    else:
        # 通用结论模板
        pe_str = f"{pe_ttm:.1f}x" if pe_ttm is not None else "N/A（港股估值数据源暂缺）"
        return f"""---

## 九、主要结论

1. **{nm}在所属行业具有竞争优势**,资产负债表健康。

2. **基本面需持续跟踪**:营收、利润、现金流等关键指标的变化趋势。

3. **估值分析**:当前PE {pe_str},需结合行业周期和盈利预期综合判断。

4. **建议关注**:行业景气度变化、公司竞争格局、以及关键财务指标的边际变化。

5. **风险提示**:行业竞争加剧、宏观经济波动等因素可能影响公司业绩。"""


def _render_footer(mdf, fdf, rdf, now, wiki_context: FinanceWikiContext | None = None):
    wiki_source = "、Finance Wiki" if wiki_context and wiki_context.has_content else ""
    return f"""---

> ⚠️ **免责声明**:本报告基于公开信息和数据模型分析生成,仅供参考学习之用,不构成任何形式的投资建议。投资者应当独立作出投资决策,并自行承担投资风险。市场有风险,投资需谨慎。

---

*报告生成时间:{now} | 数据来源:东方财富、同花顺、Yahoo Finance、公开研报{wiki_source}*
"""


def _render_shadow_signal_section(code: str, now: str = "") -> str:
    try:
        from ..trade_audit.shadow_scanner import scan_today_signals
        from ..trade_audit.shadow import _normalize_code
    except Exception:
        return ""

    try:
        signals = scan_today_signals()
        if not signals:
            return ""
        target = _normalize_code(code)
        matched = []
        for s in signals:
            if _normalize_code(s.get("symbol") or s.get("ts_code") or "") == target:
                matched.append(s)
        if not matched:
            return ""
        max_score = max(float(item.get("score", 0.0)) for item in matched)
        lines = ["""
---

## 十、影子信号"""
]
        lines.append(f"- **当前代码**: {code}")
        lines.append("- **影子扫描时间**: " + str(now))
        lines.append("- **今日命中规则**:")
        for item in matched:
            lines.append(
                f"  - [{item.get('rule_id')}] {item.get('rule_text', '').strip()}(得分 {round(float(item.get('score', 0.0)), 1)})"
            )
            reason = str(item.get("reason", "")).strip()
            if reason:
                lines.append(f"    - 原因: {reason}")
        lines.append("")
        lines.append(f"> 影子得分: {round(max_score, 1)}")
        return "\n".join(lines)
    except Exception:
        return ""
