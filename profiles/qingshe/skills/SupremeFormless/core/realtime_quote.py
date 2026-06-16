"""
实时行情模块 — 通达信实时数据与腾讯财经 HTTP fallback。

主选 pytdx（通达信 TCP），失败时自动 fallback 到腾讯财经 HTTP API。
统一返回格式，调用方无需感知底层实现。
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

# ── 服务器配置 ──────────────────────────────────────────────────
# 备选服务器池（pytdx 自动测速后使用，也可手动指定）
TDX_SERVER_POOL: list[tuple[str, int]] = [
    ("180.153.18.170", 7709),
    ("180.153.18.171", 7709),
    ("119.147.212.81", 7709),
    ("120.77.21.226", 7709),
    ("124.70.71.18", 7709),
    ("123.126.144.148", 7709),
]

# 超时配置（秒）
TDX_CONNECT_TIMEOUT = 3.0
TDX_QUERY_TIMEOUT = 5.0
TENCENT_HTTP_TIMEOUT = 5.0


# ── 工具函数 ────────────────────────────────────────────────────

# 沪市指数代码：上证指数/深证成指/创业板指等虽以 0/3 开头，但归属上海市场
_SH_INDEX_CODES: frozenset[str] = frozenset({
    "000001",  # 上证指数
    "000002",  # Ａ股指数
    "000003",  # Ｂ股指数
    "000010",  # 上证180
    "000016",  # 上证50
    "000300",  # 沪深300
    "000688",  # 科创50
    "000852",  # 中证1000
    "000903",  # 中证100
    "000905",  # 中证500
    "000906",  # 中证800
})


def _normalize_code(code: str) -> tuple[str, str | None]:
    """归一化股票代码：剥离 sh/sz 前缀或 .SH/.SZ 后缀。

    Returns:
        (normalized_code, market_hint) — market_hint 为 "SH" / "SZ" / None
    """
    upper = code.upper()
    if upper.endswith(".SH"):
        return code[:-3], "SH"
    if upper.endswith(".SZ"):
        return code[:-3], "SZ"
    lower = code.lower()
    if lower.startswith("sh"):
        return code[2:], "SH"
    if lower.startswith("sz"):
        return code[2:], "SZ"
    return code, None


def _code_to_market(code: str) -> int:
    """将股票代码转成 pytdx market 代号。

    0=深圳, 1=上海.
    优先级：后缀/前缀 > 沪市指数集合 > 首位数字规则
    """
    normalized, hint = _normalize_code(code)
    if hint == "SH":
        return 1
    if hint == "SZ":
        return 0
    if normalized in _SH_INDEX_CODES:
        return 1  # 上海（沪市指数）
    return 1 if normalized.startswith("6") else 0


def _code_to_prefix(code: str) -> str:
    """将股票代码转成腾讯财经前缀（sh/sz）。

    优先级：后缀/前缀 > 沪市指数集合 > 首位数字规则
    """
    normalized, hint = _normalize_code(code)
    if hint == "SH":
        return "sh"
    if hint == "SZ":
        return "sz"
    if normalized in _SH_INDEX_CODES:
        return "sh"
    return "sh" if normalized.startswith("6") else "sz"


# ── 腾讯财经 HTTP API ─────────────────────────────────────────

_QUOTE_FIELD_NAMES: list[str] = [
    "market", "name", "code", "price", "prev_close", "open", "volume",
    "bid_vol", "ask_vol", "bid1", "bid1_vol", "bid2", "bid2_vol",
    "bid3", "bid3_vol", "bid4", "bid4_vol", "bid5", "bid5_vol",
    "ask1", "ask1_vol", "ask2", "ask2_vol", "ask3", "ask3_vol",
    "ask4", "ask4_vol", "ask5", "ask5_vol",
    "recent_trade", "time", "change", "change_pct", "high", "low",
    "amount", "turnover", "pe", "high52w", "low52w",
]


def _parse_tencent_quote(raw: str) -> dict[str, Any]:
    """解析腾讯财经单只股票行情字符串。

    格式: v_sh600519="0~贵州茅台~600519~1384.79~..."
    """
    # 提取 = 后面的引号内内容
    m = re.search(r'="([^"]*)"', raw)
    if not m:
        return {}
    fields = m.group(1).split("~")
    result: dict[str, Any] = {}
    for i, name in enumerate(_QUOTE_FIELD_NAMES):
        val = fields[i] if i < len(fields) else ""
        if name in ("price", "prev_close", "open", "high", "low",
                     "change", "change_pct", "amount", "turnover",
                     "pe", "volume"):
            try:
                val = float(val)
            except (ValueError, TypeError):
                val = 0.0
        result[name] = val
    return result


def _tencent_realtime_quotes(codes: list[str]) -> list[dict[str, Any]]:
    """通过腾讯财经 HTTP API 获取批量实时行情。"""
    if not codes:
        return []

    # 拼接请求参数：sh600519,sz000858（需剥离 .SH/.SZ 后缀）
    params = ",".join(
        f"{_code_to_prefix(c)}{_normalize_code(c)[0]}" for c in codes
    )
    url = f"https://qt.gtimg.cn/q={params}"

    try:
        resp = requests.get(url, timeout=TENCENT_HTTP_TIMEOUT)
        resp.raise_for_status()
        # 编码：腾讯返回可能是 gbk
        resp.encoding = "gbk"
    except Exception as e:
        logger.error(f"腾讯行情请求失败: {e}")
        raise

    lines = resp.text.strip().split("\n")
    results: list[dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line or "=" not in line:
            continue
        try:
            data = _parse_tencent_quote(line)
            if data:
                results.append(data)
        except Exception:
            logger.warning(f"解析腾讯行情失败: {line[:80]}")

    # 按原始顺序重排（Tencent 返回 6 位代码，需归一化比对）
    normalized_set = {_normalize_code(c)[0] for c in codes}
    results = [r for r in results if r.get("code", "") in normalized_set]
    return results


def _tencent_kline(
    code: str, period: str = "daily", count: int = 100
) -> list[dict[str, Any]]:
    """通过腾讯财经 HTTP API 获取 K 线数据。

    period 映射:
      - daily / day → day
      - 5min / 1min → 暂不支持，返回空
    """
    if period not in ("daily", "day"):
        logger.warning(f"腾讯 K 线不支持周期 {period}，仅支持日线")
        return []

    prefix = _code_to_prefix(code)
    normalized_code = _normalize_code(code)[0]
    url = (
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
        f"?param={prefix}{normalized_code},day,,,{count},qfq"
    )

    try:
        resp = requests.get(url, timeout=TENCENT_HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logger.error(f"腾讯 K 线请求失败: {e}")
        raise

    # 腾讯 K 线结构: data[prefix+code]["day"] or ["qfqday"]
    try:
        stock_key = f"{prefix}{normalized_code}"
        day_key = "qfqday"  # 前复权日线
        klines = data.get("data", {}).get(stock_key, {}).get(day_key, [])
        if not klines:
            klines = data.get("data", {}).get(stock_key, {}).get("day", [])
    except Exception:
        klines = []

    results: list[dict[str, Any]] = []
    for row in klines[-count:]:
        try:
            results.append({
                "date": str(row[0]),
                "open": float(row[1]),
                "close": float(row[2]),
                "high": float(row[3]),
                "low": float(row[4]),
                "volume": float(row[5]) if len(row) > 5 else 0.0,
            })
        except (ValueError, IndexError):
            continue

    return results


# ── pytdx API 封装 ─────────────────────────────────────────────

class _TdxClient:
    """pytdx 客户端封装，支持自动服务器发现与重连。"""

    def __init__(self):
        self._api = None
        self._connected = False
        self._server: tuple[str, int] | None = None

    @property
    def api(self):
        if self._api is None:
            from pytdx.hq import TdxHq_API
            self._api = TdxHq_API()
        return self._api

    def _discover_server(self) -> tuple[str, int] | None:
        """自动发现最优服务器。"""
        try:
            from pytdx.hq import TdxHq_API
            tmp = TdxHq_API()
            # 用 bestip 测速
            best = tmp.get_and_parse_block_info("bestip")
            if best and "ip" in best and "port" in best:
                return (best["ip"], best["port"])
        except Exception:
            logger.debug("bestip 测速失败，使用服务器池", exc_info=True)

        # 逐个尝试
        for ip, port in TDX_SERVER_POOL:
            tmp = None
            try:
                tmp = TdxHq_API()
                if tmp.connect(ip, port, time_out=TDX_CONNECT_TIMEOUT):
                    tmp.disconnect()
                    return (ip, port)
            except Exception:
                continue
            finally:
                if tmp is not None:
                    try:
                        tmp.disconnect()
                    except Exception:
                        pass

        return None

    def connect(self) -> bool:
        """连接最优通达信服务器。"""
        if self._connected:
            return True

        server = self._discover_server()
        if not server:
            logger.error("无法发现可用通达信服务器")
            return False

        try:
            self._connected = self.api.connect(
                server[0], server[1], time_out=TDX_CONNECT_TIMEOUT
            )
            if self._connected:
                self._server = server
                logger.info(f"已连接通达信服务器 {server[0]}:{server[1]}")
            return self._connected
        except Exception as e:
            logger.error(f"连接通达信服务器失败: {e}")
            return False

    def disconnect(self):
        """断开连接。"""
        if self._api and self._connected:
            try:
                self._api.disconnect()
            except Exception:
                pass
        self._connected = False

    def ensure_connected(self) -> bool:
        """确保连接可用，失败自动重试。"""
        if self._connected:
            return True
        return self.connect()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *args):
        self.disconnect()


# ── 统一接口 ────────────────────────────────────────────────────

def get_realtime_quotes(codes: list[str]) -> list[dict[str, Any]]:
    """批量获取实时行情报价。

    Args:
        codes: 股票代码列表，格式 ["600519", "000858", "000001"]

    Returns:
        统一格式的行情列表，每项包含:
        - code: 股票代码
        - name: 股票名称
        - price: 现价
        - prev_close: 昨收
        - open: 开盘价
        - high: 最高价
        - low: 最低价
        - volume: 成交量
        - amount: 成交额
        - change: 涨跌额
        - change_pct: 涨跌幅 (%)
        - time: 行情时间
    """
    if not codes:
        return []

    # ── 主路径：pytdx ──
    try:
        result = _pytdx_realtime_quotes(codes)
        if result:  # 非空才返回，空结果 fallback 腾讯
            return result
        logger.warning("pytdx 返回空结果，fallback 腾讯")
    except Exception as e:
        logger.warning(f"pytdx 行情失败，fallback 腾讯: {e}")

    # ── fallback：腾讯财经 HTTP ──
    return _tencent_realtime_quotes(codes)


def _pytdx_realtime_quotes(codes: list[str]) -> list[dict[str, Any]]:
    """pytdx 批量实时报价（内部方法）。"""
    # pytdx 每次最多约 80 只
    batch_size = 80
    all_results: list[dict[str, Any]] = []

    with _TdxClient() as client:
        if not client.ensure_connected():
            raise ConnectionError("无法连接通达信服务器")

        for i in range(0, len(codes), batch_size):
            batch = codes[i:i + batch_size]
            queries = [(_code_to_market(c), _normalize_code(c)[0]) for c in batch]
            try:
                raw = client.api.get_security_quotes(queries)
            except Exception as e:
                logger.error(f"pytdx get_security_quotes 失败: {e}")
                raise

            if not raw:
                logger.warning("pytdx 返回空行情数据")
                continue

            for item in raw:
                all_results.append({
                    "code": str(item.get("code", "")).strip(),
                    "name": str(item.get("name", "")).strip(),
                    "price": float(item.get("price", 0) or 0),
                    "prev_close": float(item.get("last_close", 0) or 0),
                    "open": float(item.get("open", 0) or 0),
                    "high": float(item.get("high", 0) or 0),
                    "low": float(item.get("low", 0) or 0),
                    "volume": float(item.get("cur_vol", 0) or 0),
                    "amount": float(item.get("amount", 0) or 0),
                    "change": (
                        float(item.get("price", 0) or 0)
                        - float(item.get("last_close", 0) or 0)
                    ),
                    "change_pct": _calc_change_pct(
                        float(item.get("price", 0) or 0),
                        float(item.get("last_close", 0) or 0),
                    ),
                    "time": str(item.get("time", "")).strip(),
                })

    return all_results


def _calc_change_pct(price: float, prev_close: float) -> float:
    """计算涨跌幅百分比。"""
    if prev_close == 0:
        return 0.0
    return round((price - prev_close) / prev_close * 100, 2)


# ── K 线周期映射 ──
_KTYPE_MAP: dict[str, int] = {
    "1min":    8,
    "5min":    0,
    "15min":   1,
    "30min":   2,
    "60min":   3,
    "daily":   4,
    "day":     4,
    "weekly":  5,
    "monthly": 6,
}


def get_kline(
    code: str,
    period: str = "daily",
    count: int = 100,
) -> list[dict[str, Any]]:
    """获取 K 线数据。

    Args:
        code: 股票代码，如 "600519"
        period: 周期，支持 daily/day/weekly/monthly/1min/5min/15min/30min/60min
        count: 获取数量

    Returns:
        K 线列表，每项包含: date, open, close, high, low, volume
    """
    # ── 主路径：pytdx ──
    try:
        return _pytdx_kline(code, period, count)
    except Exception as e:
        logger.warning(f"pytdx K 线失败，fallback 腾讯: {e}")

    # ── fallback：腾讯财经 HTTP ──
    return _tencent_kline(code, period, count)


def _pytdx_kline(
    code: str, period: str, count: int
) -> list[dict[str, Any]]:
    """pytdx K 线获取（内部方法）。"""
    ktype = _KTYPE_MAP.get(period)
    if ktype is None:
        raise ValueError(f"不支持的周期: {period}，可选: {list(_KTYPE_MAP.keys())}")

    market = _code_to_market(code)
    normalized_code = _normalize_code(code)[0]

    with _TdxClient() as client:
        if not client.ensure_connected():
            raise ConnectionError("无法连接通达信服务器")

        try:
            raw = client.api.get_security_bars(
                ktype, market, normalized_code, 0, count
            )
        except Exception as e:
            logger.error(f"pytdx get_security_bars 失败: {e}")
            raise

        if not raw:
            return []

        results: list[dict[str, Any]] = []
        for item in raw:
            results.append({
                "date": str(item.get("datetime", "")).strip(),
                "open": float(item.get("open", 0) or 0),
                "close": float(item.get("close", 0) or 0),
                "high": float(item.get("high", 0) or 0),
                "low": float(item.get("low", 0) or 0),
                "volume": float(item.get("vol", 0) or 0),
            })

        return results


def get_ticks(code: str, count: int = 50) -> list[dict[str, Any]]:
    """获取分时成交明细。

    Args:
        code: 股票代码，如 "600519"
        count: 获取条数

    Returns:
        成交明细列表，每项包含: time, price, volume, amount, direction
        (direction: 0=卖, 1=买, 2=中性)
    """
    # ── 主路径：pytdx ──
    try:
        return _pytdx_ticks(code, count)
    except Exception as e:
        logger.error(f"pytdx 分时成交失败，无 HTTP fallback: {e}")
        raise RuntimeError(
            f"获取 {code} 分时成交失败（pytdx 不可用且无 HTTP fallback）"
        ) from e


def _pytdx_ticks(code: str, count: int) -> list[dict[str, Any]]:
    """pytdx 分时成交获取（内部方法）。"""
    market = _code_to_market(code)
    normalized_code = _normalize_code(code)[0]

    with _TdxClient() as client:
        if not client.ensure_connected():
            raise ConnectionError("无法连接通达信服务器")

        try:
            raw = client.api.get_transaction_data(
                market, normalized_code, 0, count
            )
        except Exception as e:
            logger.error(f"pytdx get_transaction_data 失败: {e}")
            raise

        if not raw:
            return []

        results: list[dict[str, Any]] = []
        for item in raw:
            results.append({
                "time": str(item.get("time", "")).strip(),
                "price": float(item.get("price", 0) or 0),
                "volume": float(item.get("vol", 0) or 0),
                "amount": float(item.get("amount", 0) or 0),
                "direction": int(item.get("buyorsell", 2) or 2),
            })

        return results


# ── 便捷函数 ────────────────────────────────────────────────────

class RealtimeQuote:
    """实时行情门面类，提供一致性接口。"""

    @staticmethod
    def get_realtime_quotes(codes: list[str]) -> list[dict[str, Any]]:
        """批量获取实时行情报价。"""
        return get_realtime_quotes(codes)

    @staticmethod
    def get_kline(
        code: str, period: str = "daily", count: int = 100
    ) -> list[dict[str, Any]]:
        """获取 K 线数据。"""
        return get_kline(code, period, count)

    @staticmethod
    def get_ticks(code: str, count: int = 50) -> list[dict[str, Any]]:
        """获取分时成交明细。"""
        return get_ticks(code, count)
