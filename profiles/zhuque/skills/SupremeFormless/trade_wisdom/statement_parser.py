"""Excel statement parser for external trade wisdom imports."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

CANONICAL_COLUMNS = [
    "ts_code",
    "name",
    "trade_type",
    "trade_date",
    "quantity",
    "price",
    "amount",
    "buy_date",
    "sell_date",
    "buy_price",
    "sell_price",
    "pnl_pct",
]

COLUMN_ALIASES: dict[str, set[str]] = {
    "ts_code": {
        "ts_code",
        "symbol",
        "code",
        "ticker",
        "证券代码",
        "股票代码",
        "代码",
        "证券编号",
        "合约代码",
    },
    "name": {"name", "stock_name", "证券名称", "股票名称", "名称", "证券简称"},
    "trade_type": {
        "trade_type",
        "side",
        "direction",
        "operation",
        "买卖方向",
        "交易方向",
        "操作",
        "业务名称",
        "委托方向",
    },
    "trade_date": {
        "trade_date",
        "date",
        "tradedate",
        "成交日期",
        "委托日期",
        "交易日期",
        "发生日期",
        "日期",
    },
    "quantity": {
        "quantity",
        "qty",
        "volume",
        "成交数量",
        "成交股数",
        "数量",
        "发生数量",
        "股份余额变动",
    },
    "price": {"price", "avgprice", "成交价格", "成交均价", "价格", "成交价"},
    "amount": {"amount", "成交金额", "发生金额", "金额", "成交额"},
    "buy_date": {"buy_date", "buydate", "买入日期", "买入时间", "开仓日期", "建仓日期"},
    "sell_date": {"sell_date", "selldate", "卖出日期", "卖出时间", "平仓日期", "清仓日期"},
    "buy_price": {"buy_price", "buyprice", "买入价格", "买入均价", "买入价", "开仓价"},
    "sell_price": {"sell_price", "sellprice", "卖出价格", "卖出均价", "卖出价", "平仓价"},
    "pnl_pct": {
        "pnl_pct",
        "return_pct",
        "profit_pct",
        "收益率",
        "盈亏比例",
        "盈亏率",
        "涨跌幅",
        "收益率%",
    },
}

TRADE_TYPE_MAP = {
    "buy": "买入",
    "b": "买入",
    "买": "买入",
    "买入": "买入",
    "证券买入": "买入",
    "担保品买入": "买入",
    "sell": "卖出",
    "s": "卖出",
    "卖": "卖出",
    "卖出": "卖出",
    "证券卖出": "卖出",
    "担保品卖出": "卖出",
}


def parse_excel(file_path: str, map_file: str | None = None) -> pd.DataFrame:
    """
    Parse an Excel trade statement into a normalized DataFrame.

    `map_file` is an optional JSON mapping of source column name to canonical
    column name, for example: {"证券代码": "ts_code", "买入日期": "buy_date"}.
    """
    path = Path(file_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Excel file not found: {path}")

    raw = _read_excel_with_header_guess(path)
    if raw.empty:
        return pd.DataFrame(columns=CANONICAL_COLUMNS)

    raw = raw.dropna(how="all").copy()
    raw.columns = [str(col).strip() for col in raw.columns]

    user_mapping = _load_map_file(map_file)
    mapping = _infer_column_mapping(raw.columns, user_mapping)
    if not mapping:
        raise ValueError("Unable to infer any trade statement columns; use --map-file")

    normalized = pd.DataFrame()
    for source_col, target_col in mapping.items():
        if target_col in CANONICAL_COLUMNS and target_col not in normalized:
            normalized[target_col] = raw[source_col]

    for column in CANONICAL_COLUMNS:
        if column not in normalized:
            normalized[column] = None

    normalized["ts_code"] = normalized["ts_code"].map(normalize_ts_code)
    normalized["name"] = normalized["name"].fillna("").map(lambda value: str(value).strip())

    for column in ("trade_date", "buy_date", "sell_date"):
        normalized[column] = normalized[column].map(normalize_trade_date)

    if "trade_type" in normalized:
        normalized["trade_type"] = normalized["trade_type"].map(normalize_trade_type)

    for column in ("quantity", "price", "amount", "buy_price", "sell_price", "pnl_pct"):
        normalized[column] = normalized[column].map(to_number)

    normalized = normalized.dropna(how="all")
    normalized = normalized[~(normalized["ts_code"].fillna("") == "")]
    normalized = normalized.drop_duplicates(
        subset=[
            "ts_code",
            "trade_date",
            "trade_type",
            "quantity",
            "price",
            "buy_date",
            "sell_date",
            "buy_price",
            "sell_price",
        ],
        keep="first",
    ).reset_index(drop=True)
    return normalized


def normalize_trade_date(value: Any) -> str:
    if pd.isna(value):
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        text = str(int(value))
        if len(text) == 8:
            return text
        try:
            parsed = pd.to_datetime(value, unit="D", origin="1899-12-30")
            return parsed.strftime("%Y%m%d")
        except Exception:
            pass
    text = str(value or "").strip()
    if not text:
        return ""
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt).strftime("%Y%m%d")
        except ValueError:
            continue
    digits = "".join(ch for ch in text if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def normalize_ts_code(value: Any) -> str:
    if pd.isna(value):
        return ""
    text = str(value).strip().upper()
    if not text or text == "NAN":
        return ""
    if re.fullmatch(r"\d+(\.0)?", text):
        text = str(int(float(text)))
    if "." in text:
        return text
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        return text
    code = digits.zfill(6)[-6:]
    if code.startswith(("6", "9")):
        return f"{code}.SH"
    if code.startswith(("0", "2", "3")):
        return f"{code}.SZ"
    if code.startswith(("4", "8")):
        return f"{code}.BJ"
    return code


def normalize_trade_type(value: Any) -> str:
    if pd.isna(value):
        return ""
    text = str(value).strip()
    lowered = text.lower()
    if lowered in TRADE_TYPE_MAP:
        return TRADE_TYPE_MAP[lowered]
    for key, normalized in TRADE_TYPE_MAP.items():
        if key in text:
            return normalized
    return text.upper()


def to_number(value: Any) -> float | None:
    if pd.isna(value):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip().replace(",", "").replace("％", "%")
    if not text or text == "--":
        return None
    multiplier = 1.0
    if text.endswith("%"):
        multiplier = 1.0
        text = text[:-1]
    try:
        return float(text) * multiplier
    except ValueError:
        return None


def _read_excel_with_header_guess(path: Path) -> pd.DataFrame:
    candidates: list[pd.DataFrame] = []
    for header in range(0, 6):
        try:
            frame = pd.read_excel(path, header=header)
        except Exception:
            if header == 0:
                raise
            continue
        if frame.empty:
            continue
        score = _header_score(frame.columns)
        candidates.append(frame.assign(__header_score=score))
    if not candidates:
        return pd.read_excel(path)
    best = max(candidates, key=lambda item: float(item["__header_score"].iloc[0]))
    return best.drop(columns=["__header_score"])


def _header_score(columns: Any) -> int:
    score = 0
    for column in columns:
        normalized = _normalize_column_name(str(column))
        for aliases in COLUMN_ALIASES.values():
            if normalized in {_normalize_column_name(alias) for alias in aliases}:
                score += 1
                break
    return score


def _load_map_file(map_file: str | None) -> dict[str, str]:
    if not map_file:
        return {}
    path = Path(map_file).expanduser()
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("--map-file must be a JSON object")
    return {str(key): str(value) for key, value in data.items()}


def _infer_column_mapping(columns: Any, user_mapping: dict[str, str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    reverse_aliases = {
        _normalize_column_name(alias): canonical
        for canonical, aliases in COLUMN_ALIASES.items()
        for alias in aliases
    }
    normalized_user_mapping = {
        _normalize_column_name(source): target for source, target in user_mapping.items()
    }

    for column in columns:
        col_text = str(column).strip()
        col_key = _normalize_column_name(col_text)
        target = normalized_user_mapping.get(col_key) or reverse_aliases.get(col_key)
        if target in CANONICAL_COLUMNS:
            mapping[col_text] = target
    return mapping


def _normalize_column_name(value: str) -> str:
    return re.sub(r"[\s_\-()/（）%％]+", "", str(value).strip().lower())
