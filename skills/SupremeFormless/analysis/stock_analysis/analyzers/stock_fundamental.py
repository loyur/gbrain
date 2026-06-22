# -*- coding: utf-8 -*-
"""
个股基本面分析（Part 2）。

流程：
  1. 先 load wiki_context 取个股页/基本面数据
  2. 如果有 wiki 数据 → 提取摘要/关键信息
  3. wiki 缺数据 → 网络搜索补充（requests + 搜索引擎）
  4. 调用 fetcher 补充实时行情/财务
  5. 组装 Markdown 段落
  6. 任一环节失败降级，不阻断
"""

from __future__ import annotations

import logging
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from ..models import PartResult

# ── 路径引导（与 fetcher.py 一致） ──────────────────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
for _p in (_PROJECT_ROOT, _PROJECT_ROOT.parent, _PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logger = logging.getLogger(__name__)

# ── helpers ──────────────────────────────────────────────────────────


def _to_float(val: Any) -> float | None:
    """安全转为 float（兼容 Decimal 等类型）。"""
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _format_end_date(end_date: str) -> str:
    """格式化截止日期为 YYYY-MM 格式。

    支持：YYYYMMDD → YYYY-MM, YYYY-MM-DD → YYYY-MM, YYYYMM → YYYY-MM
    """
    if not end_date:
        return "--"
    clean = end_date.replace("-", "").strip()
    if len(clean) >= 6:
        return f"{clean[:4]}-{clean[4:6]}"
    return clean[:7]


def _format_amount(val: Any) -> str:
    """格式化金额，自动选择亿/万。"""
    fv = _to_float(val)
    if fv is None or fv == 0:
        return "--"
    if abs(fv) >= 1e8:
        return f"{fv / 1e8:.2f}亿"
    if abs(fv) >= 1e4:
        return f"{fv / 1e4:.2f}万"
    return f"{fv:.2f}"


def _format_change(val: Any) -> str:
    """格式化涨跌幅。"""
    fv = _to_float(val)
    if fv is None:
        return "--"
    return f"{fv:+.2f}%"


def _format_pct(val: Any) -> str:
    fv = _to_float(val)
    if fv is None:
        return "--"
    return f"{fv:.2f}%"


def _format_yoy(new: Any, old: Any) -> str:
    """计算同比（%）。"""
    nv = _to_float(new)
    ov = _to_float(old)
    if nv is None or ov is None or ov == 0:
        return "--"
    return f"{(nv - ov) / abs(ov) * 100:+.1f}%"


def _trim(s: str, limit: int = 500) -> str:
    """截断字符串到 limit 字符。"""
    if len(s) <= limit:
        return s
    return s[: limit - 3].rstrip() + "..."


def _safe_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


# ── 网络搜索（轻量级补充） ──────────────────────────────────────────


def _web_search_fundamental(code: str, stock_name: str) -> dict[str, str]:
    """通过搜索引擎搜索个股基本面（主营业务、财务等），返回 dict。

    Returns:
        {"main_business": "...", "financial_summary": "...", "additional_info": "..."}
    """
    result: dict[str, str] = {}

    try:
        import requests

        query = f"{code} {stock_name} 主营业务 财务数据"
        url = f"https://www.baidu.com/s?wd={requests.utils.quote(query)}"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        }
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        html = resp.text

        # 尝试从搜索结果摘要中提取主营业务信息
        # 百度搜索结果摘要常用模式
        business_patterns = [
            rf"{re.escape(stock_name)}.*?(?:主营业务|主营|从事|生产|销售).*?(?:[。，])",
            rf"{re.escape(code)}.*?(?:主营业务|主营|从事|生产|销售).*?(?:[。，])",
        ]
        for pat in business_patterns:
            m = re.search(pat, html)
            if m:
                result["main_business"] = _trim(m.group(0), 300)
                break

        if not result.get("main_business"):
            # fallback: 抓页面 title 或 meta description
            m = re.search(r'<meta\s+name="description"\s+content="([^"]+)"', html, re.IGNORECASE)
            if m:
                desc = m.group(1)
                if stock_name in desc or code in desc:
                    result["main_business"] = _trim(desc, 300)
                    result["additional_info"] = "[网络搜索] 来自百度摘要"

        if not result.get("main_business"):
            result["main_business"] = f"[网络搜索] 搜索到 {stock_name}({code}) 相关结果，需打开具体页面获取详细主营业务信息"

        result["source"] = "[网络搜索]"
    except Exception as e:
        logger.warning(f"web_search_fundamental failed for {code}: {e}")
        result["main_business"] = ""
        result["source"] = ""

    return result


# ── 核心分析函数 ─────────────────────────────────────────────────────


def analyze(code: str) -> PartResult:
    """执行个股基本面分析，返回 PartResult。

    Args:
        code: A 股 ts_code，如 "600519.SH"

    Returns:
        PartResult with phase="fundamental", title="## 二、个股基本面"
    """
    # 优先尝试导入各模块（独立降级）
    wiki_ctx = None
    wiki_page = None
    stock_name = ""
    wiki_updated = ""
    wiki_source = ""
    wiki_summary = ""
    wiki_key_info = ""

    # 1) Wiki 数据
    try:
        from ..wiki_context import load_finance_wiki_context

        wiki_ctx = load_finance_wiki_context(code)
        if wiki_ctx and wiki_ctx.has_content and wiki_ctx.stock_page:
            wiki_page = wiki_ctx.stock_page
            stock_name = wiki_page.title or ""
            wiki_updated = wiki_page.updated
            wiki_summary = wiki_page.summary
            wiki_key_info = wiki_page.key_info
            wiki_source = "Finance Wiki"
    except Exception as e:
        logger.warning(f"load_finance_wiki_context failed: {e}")

    # 2) 网络补充（如果 wiki 没有所需数据）
    web_data: dict[str, str] = {}
    need_web = not wiki_ctx or not wiki_ctx.has_content or not wiki_summary
    if need_web:
        try:
            web_data = _web_search_fundamental(code, stock_name or code)
        except Exception as e:
            logger.warning(f"_web_search_fundamental failed: {e}")

    # 3) 获取股票名称（从 fetcher 补充）
    if not stock_name:
        try:
            from ..fetcher import fetch_stock_info

            info = fetch_stock_info(code)
            stock_name = info.get("name", "") or code
        except Exception as e:
            logger.warning(f"fetch_stock_info failed: {e}")
            stock_name = code

    # 4) 实时行情
    quote_info: dict[str, Any] = {"price": None, "change_pct": None, "name": ""}
    try:
        from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes

        quotes = get_realtime_quotes([code])
        if quotes:
            q = quotes[0]
            quote_info = {
                "price": q.get("price"),
                "change_pct": q.get("change_pct"),
                "name": q.get("name", stock_name),
                "volume": q.get("volume"),
                "amount": q.get("amount"),
                "high": q.get("high"),
                "low": q.get("low"),
                "open": q.get("open"),
                "prev_close": q.get("prev_close"),
                "time": q.get("time"),
            }
            if q.get("name"):
                stock_name = q.get("name", stock_name)
    except Exception as e:
        logger.warning(f"get_realtime_quotes failed: {e}")

    # 5) 估值数据（用于市值）
    valuation: dict[str, Any] = {}
    try:
        from ..fetcher import fetch_valuation

        valuation = fetch_valuation(code)
    except Exception as e:
        logger.warning(f"fetch_valuation failed: {e}")

    # 6) 财务数据
    financials: list[dict] = []
    roe_data: dict[str, float] = {}
    try:
        from ..fetcher import fetch_financials, fetch_roa_roe

        financials = fetch_financials(code)
        roe_data = fetch_roa_roe(code)
    except Exception as e:
        logger.warning(f"fetch_financials/roe failed: {e}")

    # 7) 组装 Markdown
    markdown = _build_markdown(
        code=code,
        stock_name=stock_name,
        wiki_source=wiki_source,
        wiki_updated=wiki_updated,
        wiki_summary=wiki_summary,
        wiki_key_info=wiki_key_info,
        web_data=web_data,
        quote=quote_info,
        valuation=valuation,
        financials=financials,
        roe_data=roe_data,
    )

    return PartResult(
        phase="fundamental",
        title="## 二、个股基本面",
        markdown=markdown,
        meta={
            "code": code,
            "stock_name": stock_name,
            "has_wiki": wiki_ctx.has_content if wiki_ctx else False,
            "has_web": bool(web_data.get("main_business")),
            "financial_count": len(financials),
        },
    )


# ── Markdown 构建 ────────────────────────────────────────────────────


def _build_markdown(
    code: str,
    stock_name: str,
    wiki_source: str,
    wiki_updated: str,
    wiki_summary: str,
    wiki_key_info: str,
    web_data: dict[str, str],
    quote: dict[str, Any],
    valuation: dict[str, Any],
    financials: list[dict],
    roe_data: dict[str, float],
) -> str:
    """组装基本面 Markdown 段落。"""
    lines: list[str] = []

    # ── 标题行 ──
    source_label = wiki_source
    if source_label and wiki_updated:
        source_label += f"（{wiki_updated}）"
    elif web_data.get("source"):
        source_label = web_data["source"]
    else:
        source_label = "综合数据"

    # stock_name 可能自带 "(code)"，避免重复
    name_for_header = stock_name
    if code in name_for_header and "(" in name_for_header:
        # stock_name 形如 "贵州茅台 (600519.SH)"，只取名称部分
        name_for_header = name_for_header.split("(")[0].strip()

    lines.append(f"**{name_for_header}（{code}）** | 来源：{source_label}")
    lines.append("")

    # ── 一句话定位 ──
    if wiki_summary:
        lines.append(f"**一句话定位：** {wiki_summary}")
        lines.append("")
    elif web_data.get("main_business"):
        lines.append(f"**一句话定位：** {web_data['main_business']}")
        lines.append("")

    # ── 关键信息 ──
    if wiki_key_info:
        # 去噪：替换非目标股票的 A 股代码
        wiki_key_info = re.sub(
            r"\b\d{6}\.(?:SH|SZ|BJ)\b",
            lambda m: m.group(0) if m.group(0) == code else "...",
            wiki_key_info,
        )
        lines.append(f"**关键信息：** {wiki_key_info}")
        lines.append("")
    elif web_data.get("additional_info"):
        lines.append(f"**关键信息：** {web_data['additional_info']}")
        lines.append("")

    # ── 实时行情 ──
    price = quote.get("price")
    change_pct = quote.get("change_pct")
    price_str = f"¥{price:.2f}" if price is not None else "暂无"
    change_str = _format_change(change_pct)

    total_mv = valuation.get("total_mv")
    circ_mv = valuation.get("circ_mv")
    mv_str = _format_amount(total_mv)
    if circ_mv is not None:
        mv_str += f"（流通{_format_amount(circ_mv)}）"

    lines.append(f"**实时行情：** 最新价 {price_str}（{change_str}）| 总市值 {mv_str}")
    lines.append("")

    # ── 财务概览 ──
    if financials and len(financials) >= 2:
        latest = financials[0]
        prev = financials[1]
        latest_date = _format_end_date(latest.get("end_date", ""))
        prev_date = _format_end_date(prev.get("end_date", ""))

        # 找对应期间的 ROE
        latest_roe = None
        prev_roe = None
        if roe_data:
            latest_roe = _find_roe_for_period(roe_data, latest.get("end_date", ""))
            prev_roe = _find_roe_for_period(roe_data, prev.get("end_date", ""))

        rev_new = latest.get("revenue")
        rev_old = prev.get("revenue")
        ni_new = latest.get("n_income")
        ni_old = prev.get("n_income")

        lines.append("**财务概览（最近 2 期）：**")
        lines.append("")
        lines.append(f"| 指标 | {latest_date} | {prev_date} | 同比 |")
        lines.append("|---|---|---|---|")
        lines.append(
            f"| 营收 | {_format_amount(rev_new)} | {_format_amount(rev_old)} | {_format_yoy(rev_new, rev_old)} |"
        )
        lines.append(
            f"| 净利润 | {_format_amount(ni_new)} | {_format_amount(ni_old)} | {_format_yoy(ni_new, ni_old)} |"
        )
        lines.append(
            f"| ROE | {_format_pct(latest_roe)} | {_format_pct(prev_roe)} | -- |"
        )
        lines.append("")
    elif financials and len(financials) == 1:
        # 只有一期数据
        latest = financials[0]
        latest_date = _format_end_date(latest.get("end_date", ""))
        lines.append("**财务概览（最新一期）：**")
        lines.append("")
        lines.append(f"| 指标 | {latest_date} |")
        lines.append("|---|---|")
        lines.append(f"| 营收 | {_format_amount(latest.get('revenue'))} |")
        lines.append(f"| 净利润 | {_format_amount(latest.get('n_income'))} |")
        roe_val = None
        if roe_data:
            roe_val = _find_roe_for_period(roe_data, latest.get("end_date", ""))
        lines.append(f"| ROE | {_format_pct(roe_val)} |")
        lines.append("")
    else:
        # 无财务数据
        lines.append("**财务概览：** 暂无财务数据")
        lines.append("")

    # ── 来源说明 ──
    data_sources = []
    if wiki_source:
        data_sources.append(f"Finance Wiki（{wiki_updated or '无日期'}）")
    if web_data:
        data_sources.append("网络搜索补充")
    if financials:
        data_sources.append("Tushare 财务数据")
    if quote.get("price") is not None:
        data_sources.append("实时行情")

    if data_sources:
        lines.append(f"> 数据来源：{' / '.join(data_sources)}")
        lines.append("")

    return "\n".join(lines)


def _find_roe_for_period(roe_data: dict, end_date: str) -> float | None:
    """从 roe_data（key=YYYY-MM 或 YYYYMM）中找到最接近的 ROE。"""
    if not end_date or not roe_data:
        return None
    period_key = end_date[:7]  # YYYY-MM
    if period_key in roe_data:
        return _to_float(roe_data[period_key])

    # 尝试 YYYYMM
    period_key2 = end_date[:4] + end_date[5:7] if len(end_date) >= 7 else ""
    if period_key2 in roe_data:
        return _to_float(roe_data[period_key2])

    # 模糊匹配
    for k, v in roe_data.items():
        if k.startswith(period_key[:4]):
            return _to_float(v)
    return None
