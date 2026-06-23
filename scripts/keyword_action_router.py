#!/usr/bin/env python3
"""关键词动作路由器 — 纯文件驱动的关键词匹配路由。

用法:
    python3 scripts/keyword_action_router.py "我想买入茅台"
    python3 scripts/keyword_action_router.py "查看持仓"

作为模块导入:
    from keyword_action_router import match_keywords
    result = match_keywords("我想买入茅台")
"""

import json
import re
import shlex
import sys
from datetime import datetime
from pathlib import Path

# 定位配置文件（相对于脚本位置）
_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent
_CONFIG_PATH = _PROJECT_ROOT / "config" / "keyword_actions.yaml"
_TRADE_ACTION_RE = re.compile(r"(融资买入|买入|卖出|做T|做t|买|卖)")
_SHARES_RE = re.compile(r"(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>万)?\s*(?P<label>股|手)")
_TS_CODE_RE = re.compile(r"\b(?:(?:SH|SZ|BJ)?\d{6}|\d{6}\.(?:SH|SZ|BJ))\b", re.I)


def _load_yaml(path: Path) -> dict:
    """使用标准库 yaml（Python 3.11+）或回退手动解析。"""
    try:
        import yaml
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except ImportError:
        # 回退：极简 YAML 解析，仅支持本配置结构
        return _parse_yaml_fallback(path)


def _parse_yaml_fallback(path: Path) -> dict:
    """极简 YAML 解析器，仅处理本文件的扁平结构。"""
    import configparser
    # 用 JSON 中间格式绕过：先尝试 pyyaml，再手动
    # 这里简单做行级解析
    result: dict = {"actions": {}}
    current_action = None
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.rstrip()
            if not stripped or stripped.startswith("#"):
                continue
            # 匹配 action 名称 (4空格缩进，以冒号结尾)
            m = re.match(r"^  (\w+):\s*$", stripped)
            if m:
                current_action = m.group(1)
                result["actions"][current_action] = {}
                continue
            if current_action is None:
                continue
            # 匹配键值对
            m = re.match(r"^    (\w+):\s*(.+)$", stripped)
            if m:
                key, val = m.group(1), m.group(2).strip()
                if key == "keywords":
                    # 解析 ["a", "b", ...]
                    items = re.findall(r'"([^"]*)"', val)
                    result["actions"][current_action][key] = items
                elif key == "required_fields":
                    items = re.findall(r'"([^"]*)"', val)
                    result["actions"][current_action][key] = items
                elif key == "clarify_on_missing":
                    result["actions"][current_action][key] = val.lower() == "true"
                else:
                    result["actions"][current_action][key] = val.strip('"')
    return result


def match_keywords(message: str, config_path: Path = _CONFIG_PATH) -> dict:
    """对用户消息做关键词匹配，返回最佳匹配结果。

    Args:
        message: 用户消息文本
        config_path: YAML 配置路径

    Returns:
        dict: 匹配结果，格式见模块文档
    """
    if not message or not message.strip():
        return {"matched": False}

    config = _load_yaml(config_path)
    actions = config.get("actions", {})
    if not actions:
        return {"matched": False}

    best_match = None
    best_score = 0.0

    msg_lower = message.lower()
    msg_normalized = message.strip()

    for action_name, action_def in actions.items():
        keywords = action_def.get("keywords", [])
        score = 0.0

        for kw in keywords:
            kw_lower = kw.lower()
            # 精确匹配（优先级最高）
            if msg_normalized == kw or msg_lower == kw_lower:
                score = max(score, 1.0)
            # 包含匹配
            elif kw_lower in msg_lower:
                # 按关键词长度占比给分
                ratio = len(kw) / len(msg_normalized)
                score = max(score, 0.5 + 0.5 * ratio)

        if action_name == "traderecord" and _looks_like_trade_record(message):
            score = max(score, 0.75)

        if score > best_score:
            best_score = score
            best_match = action_name

    if best_match is None or best_score < 0.3:
        return {"matched": False}

    action_def = actions[best_match]
    required = action_def.get("required_fields", [])
    extracted_fields = _extract_required_fields(message, action_def, required)
    missing_fields = [field for field in required if not extracted_fields.get(field)]
    script = action_def.get("script", "")

    # 基础结果
    result = {
        "matched": True,
        "action": best_match,
        "description": action_def.get("description", ""),
        "script": script,
        "resolved_script": _resolve_script_template(script, extracted_fields),
        "required_fields": required,
        "missing_fields": missing_fields,
        "fields": extracted_fields,
        "clarify_on_missing": action_def.get("clarify_on_missing", False),
        "confidence": round(best_score, 2),
    }

    return result


def _extract_required_fields(message: str, action_def: dict, required: list[str]) -> dict:
    fields: dict[str, str] = {}
    keywords = action_def.get("keywords", [])

    if _is_trade_action(action_def, required):
        fields.update(_parse_trade_fields(message, keywords))
        return fields

    if "stock_code" in required:
        target = _extract_after_keyword(message, keywords)
        if target:
            fields["stock_code"] = target

    if "trade_record" in required:
        record = _extract_after_keyword(message, keywords)
        if record:
            fields["trade_record"] = record

    return fields


def _is_trade_action(action_def: dict, required: list[str]) -> bool:
    script = action_def.get("script", "")
    return "record_trade.py" in script and (
        "trade_record" in required
        or {"ts_code", "name", "action", "shares", "price"}.issubset(set(required))
    )


def _looks_like_trade_record(message: str) -> bool:
    if not message:
        return False
    return bool(_TRADE_ACTION_RE.search(message) and _SHARES_RE.search(message))


def _parse_trade_fields(message: str, keywords: list[str]) -> dict[str, str]:
    payload = _strip_trade_prefix(message, keywords)
    fields: dict[str, str] = {}
    if payload:
        fields["trade_record"] = payload

    action_text = _extract_trade_action(payload)
    if action_text:
        fields["action"] = action_text

    shares = _extract_shares(payload)
    if shares is not None:
        fields["shares"] = str(shares)

    price = _extract_price(payload)
    if price:
        fields["price"] = price

    raw_code = _extract_ts_code(payload)
    stock_name = _extract_stock_name(payload, raw_code=raw_code, price=price)
    identity = _resolve_stock_identity(stock_name=stock_name, raw_code=raw_code)
    if identity.get("ts_code"):
        fields["ts_code"] = identity["ts_code"]
    if identity.get("name"):
        fields["name"] = identity["name"]
    elif stock_name:
        fields["name"] = stock_name

    if action_text and shares is not None and price:
        fields["trade_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    return fields


def _strip_trade_prefix(message: str, keywords: list[str]) -> str:
    payload = message.strip()
    for keyword in ("持仓操作", "记录交易", "交易记录"):
        if keyword not in keywords and keyword not in payload:
            continue
        idx = payload.find(keyword)
        if idx < 0:
            continue
        payload = payload[idx + len(keyword):].strip()
        payload = re.sub(r"^[：:，,。\s]+", "", payload).strip()
        break
    return payload


def _extract_trade_action(payload: str) -> str:
    match = _TRADE_ACTION_RE.search(payload)
    if not match:
        return ""
    text = match.group(1)
    if text in {"买入", "买", "融资买入"}:
        return "buy"
    if text in {"卖出", "卖"}:
        return "sell"
    return ""


def _extract_shares(payload: str) -> int | None:
    match = _SHARES_RE.search(payload)
    if not match:
        return None
    value = float(match.group("value").replace(",", ""))
    if match.group("unit") == "万":
        value *= 10000
    if match.group("label") == "手":
        value *= 100
    return int(value)


def _extract_price(payload: str) -> str:
    explicit = re.search(r"(?:价格|成交价|价|@)\s*([0-9]+(?:\.[0-9]+)?)", payload)
    if explicit:
        return _normalize_decimal(explicit.group(1))

    action_match = _TRADE_ACTION_RE.search(payload)
    if action_match:
        before = payload[:action_match.start()]
        before_numbers = list(re.finditer(r"([0-9]+(?:\.[0-9]+)?)\s*(?:元|块)?\s*$", before))
        if before_numbers:
            return _normalize_decimal(before_numbers[-1].group(1))

    candidates: list[str] = []
    for match in re.finditer(r"(?<!\d)([0-9]+(?:\.[0-9]+)?)(?!\d)", payload):
        token = match.group(1)
        span_text = payload[match.start(): match.end() + 2]
        if len(token) == 6 and _normalize_ts_code(token):
            continue
        if re.search(r"^\d+(?:\.\d+)?\s*(?:万)?\s*(?:股|手)", span_text):
            continue
        candidates.append(token)
    decimal_candidates = [token for token in candidates if "." in token]
    if decimal_candidates:
        return _normalize_decimal(decimal_candidates[0])
    if candidates:
        return _normalize_decimal(candidates[-1])
    return ""


def _normalize_decimal(value: str) -> str:
    return value.strip().rstrip("0").rstrip(".") if "." in value else value.strip()


def _extract_ts_code(payload: str) -> str:
    match = _TS_CODE_RE.search(payload)
    return match.group(0) if match else ""


def _extract_stock_name(payload: str, *, raw_code: str = "", price: str = "") -> str:
    text = payload
    text = re.sub(r"(?:持仓操作|记录交易|交易记录)", " ", text)
    text = _TRADE_ACTION_RE.sub(" ", text)
    text = _SHARES_RE.sub(" ", text)
    text = re.sub(r"(?:价格|成交价|价|@)\s*[0-9]+(?:\.[0-9]+)?", " ", text)
    if raw_code:
        text = text.replace(raw_code, " ")
    if price:
        text = re.sub(rf"(?<!\d){re.escape(price)}(?:\.0+)?(?!\d)\s*(?:元|块)?", " ", text)
    text = re.sub(r"[：:，,。；;（）()\[\]【】]", " ", text)

    stopwords = {"价格", "成交价", "元", "块", "股", "手", "万", "融资"}
    candidates = []
    for token in re.split(r"\s+", text.strip()):
        token = token.strip()
        if not token or token in stopwords:
            continue
        if re.fullmatch(r"[0-9.]+", token):
            continue
        if _normalize_ts_code(token):
            continue
        if re.search(r"[\u4e00-\u9fff]", token):
            candidates.append(token)
    return max(candidates, key=len) if candidates else ""


def _resolve_stock_identity(*, stock_name: str = "", raw_code: str = "") -> dict[str, str]:
    ts_code = _normalize_ts_code(raw_code) if raw_code else ""
    if ts_code:
        db_identity = _lookup_stock_by_code(ts_code)
        return {"ts_code": ts_code, "name": db_identity.get("name") or stock_name}
    if not stock_name:
        return {}

    db_identity = _lookup_stock_by_name(stock_name)
    if db_identity:
        return db_identity

    file_identity = _lookup_stock_in_finance_pages(stock_name)
    if file_identity:
        return file_identity

    return {"name": stock_name}


def _lookup_stock_by_name(stock_name: str) -> dict[str, str]:
    like_name = f"%{stock_name}%"
    queries = [
        (
            "SELECT ts_code, name FROM public.stock_trades "
            "WHERE name = %s OR name ILIKE %s ORDER BY trade_time DESC NULLS LAST LIMIT 1",
            (stock_name, like_name),
        ),
        (
            "SELECT ts_code, name FROM public.stock_trades "
            "WHERE name = %s OR name ILIKE %s ORDER BY trade_date DESC NULLS LAST LIMIT 1",
            (stock_name, like_name),
        ),
        (
            "SELECT ts_code, name FROM public.portfolio_holding "
            "WHERE name = %s OR name ILIKE %s ORDER BY buy_date DESC NULLS LAST LIMIT 1",
            (stock_name, like_name),
        ),
        (
            "SELECT ts_code, name FROM public.stock_basic "
            "WHERE name = %s OR name ILIKE %s ORDER BY ts_code LIMIT 1",
            (stock_name, like_name),
        ),
    ]
    return _first_db_identity(queries)


def _lookup_stock_by_code(ts_code: str) -> dict[str, str]:
    queries = [
        ("SELECT ts_code, name FROM public.stock_basic WHERE ts_code = %s LIMIT 1", (ts_code,)),
        (
            "SELECT ts_code, name FROM public.stock_trades "
            "WHERE ts_code = %s ORDER BY trade_date DESC NULLS LAST LIMIT 1",
            (ts_code,),
        ),
        ("SELECT ts_code, name FROM public.portfolio_holding WHERE ts_code = %s LIMIT 1", (ts_code,)),
    ]
    return _first_db_identity(queries)


def _first_db_identity(queries: list[tuple[str, tuple]]) -> dict[str, str]:
    try:
        import psycopg
        from psycopg.rows import dict_row

        if str(_PROJECT_ROOT) not in sys.path:
            sys.path.append(str(_PROJECT_ROOT))
        from skills.SupremeFormless.core.settings import get_db_url
    except Exception:
        return {}

    try:
        with psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=2) as conn:
            for sql, params in queries:
                try:
                    row = conn.execute(sql, params).fetchone()
                except Exception:
                    conn.rollback()
                    continue
                if row and row.get("ts_code"):
                    return {"ts_code": str(row["ts_code"]), "name": str(row.get("name") or "")}
    except Exception:
        return {}
    return {}


def _lookup_stock_in_finance_pages(stock_name: str) -> dict[str, str]:
    roots = [
        _PROJECT_ROOT / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "raw" / "个股分析",
        _PROJECT_ROOT / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "raw",
    ]
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob(f"*{stock_name}*.md"):
            match = re.search(r"(\d{6}\.(?:SH|SZ|BJ))", path.name, re.I)
            text = ""
            if not match:
                try:
                    text = path.read_text(encoding="utf-8", errors="ignore")[:2000]
                except Exception:
                    text = ""
                match = re.search(r"stock_code:\s*[\"']?(\d{6}\.(?:SH|SZ|BJ))[\"']?", text, re.I)
            if match:
                name = stock_name
                if text:
                    name_match = re.search(r"stock_name:\s*[\"']?([^\"'\n]+)[\"']?", text)
                    if name_match:
                        name = name_match.group(1).strip()
                return {"ts_code": match.group(1).upper(), "name": name}
    return {}


def _normalize_ts_code(code: str) -> str:
    raw = code.strip().upper().replace(" ", "")
    prefix_match = re.fullmatch(r"(SH|SZ|BJ)(\d{6})", raw)
    if prefix_match:
        raw = f"{prefix_match.group(2)}.{prefix_match.group(1)}"
    suffix_match = re.fullmatch(r"(\d{6})\.(SH|SZ|BJ)", raw)
    if suffix_match:
        return f"{suffix_match.group(1)}.{suffix_match.group(2)}"
    if re.fullmatch(r"\d{6}", raw):
        if raw.startswith(("5", "6", "9")):
            return f"{raw}.SH"
        if raw.startswith(("4", "8")):
            return f"{raw}.BJ"
        if raw.startswith(("0", "1", "2", "3")):
            return f"{raw}.SZ"
    return ""


def _extract_after_keyword(message: str, keywords: list[str]) -> str:
    """Extract payload after the first matched keyword.

    Supports:
      - 分析个股：宁德时代
      - 分析个股 300750.SZ
      - 请帮我分析个股: 600519
    """
    if not message:
        return ""
    for keyword in sorted((kw for kw in keywords if kw), key=len, reverse=True):
        idx = message.find(keyword)
        if idx < 0:
            continue
        payload = message[idx + len(keyword):].strip()
        payload = re.sub(r"^[：:，,。\s]+", "", payload).strip()
        return payload
    return ""


def _resolve_script_template(script: str, fields: dict[str, str]) -> str:
    resolved = script
    aliases = {
        "stock_code": ["<股票代码>", "<stock_code>"],
        "trade_record": ["<交易记录>", "<trade_record>"],
        "ts_code": ["<ts_code>"],
        "name": ["<name>"],
        "action": ["<action>"],
        "shares": ["<shares>"],
        "price": ["<price>"],
        "trade_time": ["<trade_time>"],
    }
    for field_name, placeholders in aliases.items():
        value = fields.get(field_name)
        if not value:
            continue
        quoted = shlex.quote(str(value))
        for placeholder in placeholders:
            resolved = resolved.replace(placeholder, quoted)
    return resolved


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"matched": False, "error": "Usage: keyword_action_router.py <message>"},
                         ensure_ascii=False))
        sys.exit(1)

    message = " ".join(sys.argv[1:])
    result = match_keywords(message)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
