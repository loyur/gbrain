from __future__ import annotations

import re


_TS_CODE_RE = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$")
_PREFIX_RE = re.compile(r"^(SH|SZ|BJ)(\d{6})$")
_DIGIT_RE = re.compile(r"^\d{6}$")


def normalize_ts_code(code: str) -> str | None:
    """Normalize stock code to ts_code format.

    Examples:
    - ``600519`` -> ``600519.SH``
    - ``000001`` -> ``000001.SZ``
    - ``SH600519`` -> ``600519.SH``
    - ``SZ000001`` -> ``000001.SZ``
    - ``BJ430047`` -> ``430047.BJ``
    - already normalized -> unchanged (upper suffix)
    """
    if not isinstance(code, str):
        return None

    raw = code.strip().upper()
    if not raw:
        return None

    normalized = raw.replace(" ", "")

    match = _TS_CODE_RE.match(normalized)
    if match:
        digits, market = match.groups()
        return f"{digits}.{market}"

    match = _PREFIX_RE.match(normalized)
    if match:
        market, digits = match.groups()
        return f"{digits}.{market}"

    if _DIGIT_RE.match(normalized):
        if normalized.startswith(("5", "6", "9")):
            return f"{normalized}.SH"
        if normalized.startswith(("4", "8")):
            return f"{normalized}.BJ"
        if normalized.startswith(("0", "1", "2", "3")):
            return f"{normalized}.SZ"

    return None
