#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unified AKShare fallback client.

AKShare is a T2 fallback source for gaps where the Tushare T1 chain returns no
usable data. This module keeps AKShare access behind one small surface, applies
timeouts/retries, and normalizes records to the field names used by the
SupremeFormless Tushare mirror tables.
"""

from __future__ import annotations

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import date, datetime
from typing import Any, Iterable, Mapping

import pandas as pd

logger = logging.getLogger(__name__)

AKSHARE_SOURCE = "akshare"
AKSHARE_TIER = "T2"
DEFAULT_TIMEOUT_SECONDS = float(os.environ.get("AKSHARE_TIMEOUT_SECONDS", "20"))
DEFAULT_MAX_RETRIES = max(0, int(os.environ.get("AKSHARE_MAX_RETRIES", "2")))
DEFAULT_BACKOFFS = (1.0, 2.0, 4.0)

_RETRYABLE_KEYWORDS = (
    "timeout",
    "timed out",
    "connection",
    "remote",
    "temporarily",
    "429",
    "too many",
    "reset",
    "refused",
)


class AKShareError(RuntimeError):
    """Base error for AKShare fallback failures."""


class AKShareUnavailableError(AKShareError):
    """AKShare package or API function is unavailable."""


def _is_retryable_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(keyword in message for keyword in _RETRYABLE_KEYWORDS)


def _normalize_date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")

    text = str(value).strip()
    if not text:
        return None
    if len(text) == 8 and text.isdigit():
        return text

    try:
        return pd.to_datetime(text).strftime("%Y%m%d")
    except Exception:
        digits = "".join(ch for ch in text if ch.isdigit())
        return digits[:8] if len(digits) >= 8 else text


def _clean_number(value: Any) -> Any:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip().replace(",", "")
    if not text or text in {"-", "--", "nan", "NaN"}:
        return None
    multiplier = 1
    if text.endswith("亿"):
        multiplier = 100000000
        text = text[:-1]
    elif text.endswith("万"):
        multiplier = 10000
        text = text[:-1]
    try:
        return float(text) * multiplier
    except ValueError:
        return value


def _first_value(record: Mapping[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        value = record.get(key)
        if value is not None and value != "":
            return value
    return None


def _rows_from_payload(payload: Any) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if isinstance(payload, pd.DataFrame):
        if payload.empty:
            return []
        return [dict(row) for row in payload.to_dict("records")]
    if isinstance(payload, list):
        return [dict(row) for row in payload if isinstance(row, Mapping)]
    if isinstance(payload, Mapping):
        items = payload.get("data") or payload.get("items") or payload.get("rows")
        if items is not None:
            return _rows_from_payload(items)
        return [dict(payload)]
    return []


class AKShareClient:
    """Small AKShare wrapper with retry, timeout, and field normalization."""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries

    def _akshare_module(self) -> Any:
        try:
            import akshare as ak  # type: ignore
        except Exception as exc:  # pragma: no cover - depends on runtime env
            raise AKShareUnavailableError("akshare 未安装或不可导入") from exc
        return ak

    def call_raw(self, api_name: str, **kwargs: Any) -> Any:
        """Call one AKShare API and return its raw payload."""
        ak = self._akshare_module()
        func = getattr(ak, api_name, None)
        if func is None:
            raise AKShareUnavailableError(f"akshare 未提供接口: {api_name}")

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            executor: ThreadPoolExecutor | None = None
            future: Any | None = None
            try:
                executor = ThreadPoolExecutor(max_workers=1)
                future = executor.submit(func, **kwargs)
                result = future.result(timeout=self.timeout)
                executor.shutdown(wait=True)
                return result
            except FutureTimeoutError as exc:
                if future is not None:
                    future.cancel()
                last_error = AKShareError(f"akshare 接口超时: {api_name}")
            except Exception as exc:  # pragma: no cover - network/provider dependent
                last_error = exc
            finally:
                if executor is not None:
                    executor.shutdown(wait=False, cancel_futures=True)

            retryable = isinstance(last_error, AKShareError) or _is_retryable_error(last_error)
            if retryable and attempt < self.max_retries:
                wait_seconds = DEFAULT_BACKOFFS[min(attempt, len(DEFAULT_BACKOFFS) - 1)]
                logger.warning(
                    "AKShare 重试 api=%s attempt=%s/%s wait=%.1fs params=%s error=%s",
                    api_name,
                    attempt + 1,
                    self.max_retries,
                    wait_seconds,
                    {k: kwargs[k] for k in list(kwargs)[:4]},
                    last_error,
                )
                time.sleep(wait_seconds)
                continue
            break

        raise AKShareError(f"AKShare 调用失败 api={api_name}: {last_error}") from last_error

    def call(self, api_name: str, **kwargs: Any) -> list[dict[str, Any]]:
        """Call one AKShare API and return normalized records."""
        raw = self.call_raw(api_name, **kwargs)
        rows = self.standardize(api_name, _rows_from_payload(raw), **kwargs)
        logger.info("AKShare api=%s rows=%s", api_name, len(rows))
        return rows

    def standardize(self, api_name: str, rows: Iterable[Mapping[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
        """Normalize AKShare API payloads to SupremeFormless field names."""
        normalizer = {
            "stock_zh_a_hist": self._standardize_stock_zh_a_hist,
            "stock_individual_fund_flow": self._standardize_stock_individual_fund_flow,
            "stock_board_industry_name_em": self._standardize_eastmoney_industry_boards,
            "stock_board_concept_name_em": self._standardize_eastmoney_concept_boards,
            "weibo_hot_search": self._standardize_weibo_hot_search,
            "stock_weibo_hot_search": self._standardize_weibo_hot_search,
            "stock_weibo_nlp_weibo_hot_search": self._standardize_weibo_hot_search,
        }.get(api_name, self._standardize_passthrough)
        return normalizer(api_name, rows, **kwargs)

    def fetch_stock_daily(
        self,
        ts_code: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        adjust: str = "qfq",
    ) -> list[dict[str, Any]]:
        symbol = ts_code.split(".", 1)[0]
        rows = self.call("stock_zh_a_hist", symbol=symbol, period="daily", adjust=adjust, ts_code=ts_code)
        return _filter_date_range(rows, start_date=start_date, end_date=end_date)

    def fetch_fund_flow(self, ts_code: str) -> list[dict[str, Any]]:
        symbol, market = _split_ts_code(ts_code)
        return self.call("stock_individual_fund_flow", stock=symbol, market=market, ts_code=ts_code)

    def fetch_eastmoney_boards(self, board_type: str) -> list[dict[str, Any]]:
        if board_type == "industry":
            return self.call("stock_board_industry_name_em")
        if board_type == "concept":
            return self.call("stock_board_concept_name_em")
        raise ValueError(f"不支持的东方财富板块类型: {board_type}")

    def fetch_weibo_hot_search(self) -> list[dict[str, Any]]:
        last_error: Exception | None = None
        for api_name in ("weibo_hot_search", "stock_weibo_hot_search", "stock_weibo_nlp_weibo_hot_search"):
            try:
                rows = self.call(api_name)
                if rows:
                    return rows
            except Exception as exc:
                last_error = exc
        raise AKShareUnavailableError(f"akshare 未提供可用微博热搜接口: {last_error}") from last_error

    def _with_metadata(self, api_name: str, row: dict[str, Any]) -> dict[str, Any]:
        row.setdefault("data_source", AKSHARE_SOURCE)
        row.setdefault("data_source_tier", AKSHARE_TIER)
        row.setdefault("source_api", api_name)
        return row

    def _standardize_passthrough(
        self,
        api_name: str,
        rows: Iterable[Mapping[str, Any]],
        **_kwargs: Any,
    ) -> list[dict[str, Any]]:
        return [self._with_metadata(api_name, dict(row)) for row in rows]

    def _standardize_stock_zh_a_hist(
        self,
        api_name: str,
        rows: Iterable[Mapping[str, Any]],
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        ts_code = kwargs.get("ts_code")
        normalized: list[dict[str, Any]] = []
        for row in rows:
            trade_date = _normalize_date(_first_value(row, ("trade_date", "日期", "date")))
            if not trade_date:
                continue
            normalized.append(
                self._with_metadata(
                    api_name,
                    {
                        "ts_code": ts_code,
                        "trade_date": trade_date,
                        "open": _clean_number(_first_value(row, ("open", "开盘"))),
                        "high": _clean_number(_first_value(row, ("high", "最高"))),
                        "low": _clean_number(_first_value(row, ("low", "最低"))),
                        "close": _clean_number(_first_value(row, ("close", "收盘"))),
                        "pre_close": _clean_number(_first_value(row, ("pre_close", "昨收"))),
                        "pct_chg": _clean_number(_first_value(row, ("pct_chg", "涨跌幅"))),
                        "vol": _clean_number(_first_value(row, ("vol", "volume", "成交量"))),
                        "amount": _clean_number(_first_value(row, ("amount", "成交额"))),
                        "turnover_rate": _clean_number(_first_value(row, ("turnover_rate", "换手率"))),
                    },
                )
            )
        return normalized

    def _standardize_stock_individual_fund_flow(
        self,
        api_name: str,
        rows: Iterable[Mapping[str, Any]],
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        ts_code = kwargs.get("ts_code")
        normalized: list[dict[str, Any]] = []
        for row in rows:
            trade_date = _normalize_date(_first_value(row, ("trade_date", "日期", "date")))
            if not trade_date:
                continue
            normalized.append(
                self._with_metadata(
                    api_name,
                    {
                        "trade_date": trade_date,
                        "date": trade_date,
                        "ts_code": ts_code,
                        "close": _clean_number(_first_value(row, ("close", "收盘价"))),
                        "pct_change": _clean_number(_first_value(row, ("pct_change", "涨跌幅"))),
                        "net_mf_amount": _clean_number(_first_value(row, ("net_mf_amount", "主力净流入-净额"))),
                        "main_net_amount": _clean_number(_first_value(row, ("main_net_amount", "主力净流入-净额"))),
                        "main_net_pct": _clean_number(_first_value(row, ("main_net_pct", "主力净流入-净占比"))),
                        "xl_net_amount": _clean_number(_first_value(row, ("xl_net_amount", "超大单净流入-净额"))),
                        "xl_net_pct": _clean_number(_first_value(row, ("xl_net_pct", "超大单净流入-净占比"))),
                        "large_net_amount": _clean_number(_first_value(row, ("large_net_amount", "大单净流入-净额"))),
                        "large_net_pct": _clean_number(_first_value(row, ("large_net_pct", "大单净流入-净占比"))),
                        "mid_net_amount": _clean_number(_first_value(row, ("mid_net_amount", "中单净流入-净额"))),
                        "mid_net_pct": _clean_number(_first_value(row, ("mid_net_pct", "中单净流入-净占比"))),
                        "small_net_amount": _clean_number(_first_value(row, ("small_net_amount", "小单净流入-净额"))),
                        "small_net_pct": _clean_number(_first_value(row, ("small_net_pct", "小单净流入-净占比"))),
                    },
                )
            )
        return normalized

    def _standardize_eastmoney_industry_boards(
        self,
        api_name: str,
        rows: Iterable[Mapping[str, Any]],
        **_kwargs: Any,
    ) -> list[dict[str, Any]]:
        return [self._standardize_board_row(api_name, row, board_type="industry") for row in rows]

    def _standardize_eastmoney_concept_boards(
        self,
        api_name: str,
        rows: Iterable[Mapping[str, Any]],
        **_kwargs: Any,
    ) -> list[dict[str, Any]]:
        return [self._standardize_board_row(api_name, row, board_type="concept") for row in rows]

    def _standardize_board_row(self, api_name: str, row: Mapping[str, Any], *, board_type: str) -> dict[str, Any]:
        code = _first_value(row, ("code", "板块代码", "代码"))
        name = _first_value(row, ("name", "板块名称", "名称"))
        return self._with_metadata(
            api_name,
            {
                "code": str(code) if code is not None else None,
                "name": str(name).strip() if name is not None else None,
                "src": "eastmoney",
                "board_type": board_type,
                "create_date": None,
                "rank": _clean_number(_first_value(row, ("rank", "排名"))),
                "pct_chg": _clean_number(_first_value(row, ("pct_chg", "涨跌幅"))),
                "market_value": _clean_number(_first_value(row, ("market_value", "总市值"))),
                "turnover_rate": _clean_number(_first_value(row, ("turnover_rate", "换手率"))),
            },
        )

    def _standardize_weibo_hot_search(
        self,
        api_name: str,
        rows: Iterable[Mapping[str, Any]],
        **_kwargs: Any,
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for idx, row in enumerate(rows, start=1):
            title = _first_value(row, ("title", "keyword", "word", "note", "desc", "关键词"))
            if not title:
                continue
            normalized.append(
                self._with_metadata(
                    api_name,
                    {
                        "rank": _first_value(row, ("rank", "realpos", "排名")) or idx,
                        "title": str(title).strip(),
                        "content": _first_value(row, ("content", "text", "summary", "description", "详情")) or "",
                        "hotValue": _clean_number(_first_value(row, ("hotValue", "hot_value", "num", "hot", "热度"))) or 0,
                        "label_name": _first_value(row, ("label_name", "category", "标签")) or "",
                    },
                )
            )
        return normalized


def _split_ts_code(ts_code: str) -> tuple[str, str]:
    symbol, suffix = ts_code.split(".", 1)
    suffix = suffix.lower()
    market = "sh" if suffix == "sh" else "sz" if suffix == "sz" else suffix
    return symbol, market


def _filter_date_range(
    rows: Iterable[dict[str, Any]],
    *,
    start_date: str | None,
    end_date: str | None,
) -> list[dict[str, Any]]:
    start_norm = _normalize_date(start_date)
    end_norm = _normalize_date(end_date)
    filtered: list[dict[str, Any]] = []
    for row in rows:
        trade_date = _normalize_date(row.get("trade_date") or row.get("date"))
        if not trade_date:
            continue
        if start_norm and trade_date < start_norm:
            continue
        if end_norm and trade_date > end_norm:
            continue
        row["trade_date"] = trade_date
        filtered.append(row)
    return filtered


default_client = AKShareClient()
