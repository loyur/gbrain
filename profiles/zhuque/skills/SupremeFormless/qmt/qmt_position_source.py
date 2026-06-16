#!/usr/bin/env python3
"""
QMT 持仓数据源模块（QMT 实盘已下线 → 模拟盘模式）

当前仅保留 DB 读取接口与模拟盘 tick 轮询功能。
SSH/xtquant 实盘连接代码已移除。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
import logging
import os
from dotenv import load_dotenv; load_dotenv()
import queue
import time
from typing import Any, Dict, List, Optional, Sequence

from skills.SupremeFormless.core.normalization import normalize_ts_code

logger = logging.getLogger(__name__)

# QMT 实盘已下线（2026-05-21），以下配置仅保留以兼容只读 DB 访问
# SSH/xtquant 实盘连接代码已移除
QMT_ACCOUNT_ID = "8886680330"
QMT_XTQUANT_PATH = r"C:\国金证券QMT交易端\userdata_mini"


@dataclass
class TickSnapshot:
    """统一的 tick 事件结构。"""

    ts_code: str
    price: float
    high: float
    source: str
    event_time: datetime
    raw: dict[str, Any] = field(default_factory=dict)


class BaseTickStream:
    """持仓 tick 流抽象。"""

    backend = "unknown"

    def poll(self, timeout: float = 1.0) -> Optional[TickSnapshot]:
        raise NotImplementedError

    def close(self) -> None:
        return None


def _normalize_codes(ts_codes: Sequence[str]) -> list[str]:
    codes: list[str] = []
    seen: set[str] = set()
    for raw in ts_codes:
        normalized = normalize_ts_code(raw)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        codes.append(normalized)
    return codes


def _parse_event_time(value: Any) -> datetime:
    if value is None:
        return datetime.now()
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        try:
            numeric = float(value)
            if numeric > 1_000_000_000_000:
                numeric /= 1000.0
            return datetime.fromtimestamp(numeric)
        except Exception:
            return datetime.now()

    text = str(value).strip()
    if not text:
        return datetime.now()
    for parser in (datetime.fromisoformat,):
        try:
            return parser(text)
        except Exception:
            continue
    for fmt in ("%Y%m%d%H%M%S", "%Y-%m-%d %H:%M:%S", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
            if fmt == "%H:%M:%S":
                now = datetime.now()
                return parsed.replace(year=now.year, month=now.month, day=now.day)
            return parsed
        except Exception:
            continue
    return datetime.now()


def _extract_price(payload: dict[str, Any]) -> float:
    for key in (
        "lastPrice",
        "last_price",
        "price",
        "trade_price",
        "close",
        "current_price",
        "last",
    ):
        value = payload.get(key)
        if value in (None, ""):
            continue
        try:
            price = float(value)
        except Exception:
            continue
        if price > 0:
            return price
    return 0.0


def _extract_high(payload: dict[str, Any], price: float) -> float:
    for key in ("high", "high_price", "dayHigh", "highPrice"):
        value = payload.get(key)
        if value in (None, ""):
            continue
        try:
            high = float(value)
        except Exception:
            continue
        if high > 0:
            return high
    return price


def _payload_records(payload: Any) -> list[tuple[Optional[str], dict[str, Any]]]:
    if payload is None:
        return []

    if hasattr(payload, "to_dict"):
        try:
            converted = payload.to_dict("records")
        except TypeError:
            converted = payload.to_dict()
        return _payload_records(converted)

    if isinstance(payload, list):
        records: list[tuple[Optional[str], dict[str, Any]]] = []
        for item in payload:
            records.extend(_payload_records(item))
        return records

    if isinstance(payload, dict):
        direct_code = (
            payload.get("ts_code")
            or payload.get("code")
            or payload.get("stock_code")
            or payload.get("symbol")
        )
        normalized_direct = normalize_ts_code(str(direct_code)) if direct_code else None
        if normalized_direct:
            return [(normalized_direct, payload)]

        records: list[tuple[Optional[str], dict[str, Any]]] = []
        for key, value in payload.items():
            normalized_key = normalize_ts_code(str(key))
            if normalized_key:
                if isinstance(value, list) and value:
                    last = value[-1]
                    if isinstance(last, dict):
                        records.append((normalized_key, last))
                elif isinstance(value, dict):
                    records.append((normalized_key, value))
                continue
            if isinstance(value, (dict, list)):
                records.extend(_payload_records(value))
        return records

    return []


def _normalize_tick_snapshots(payload: Any, source: str) -> list[TickSnapshot]:
    snapshots: list[TickSnapshot] = []
    for ts_code, record in _payload_records(payload):
        if not ts_code:
            continue
        price = _extract_price(record)
        if price <= 0:
            continue
        snapshots.append(
            TickSnapshot(
                ts_code=ts_code,
                price=price,
                high=_extract_high(record, price),
                source=source,
                event_time=_parse_event_time(
                    record.get("time")
                    or record.get("timestamp")
                    or record.get("trade_time")
                    or record.get("lastTime")
                    or record.get("datetime")
                ),
                raw=dict(record),
            )
        )
    return snapshots


class QMTPollingTickStream(BaseTickStream):
    """使用 MiniQMT sidecar 轮询当前价，作为 xtquant 不可用时的兜底。"""

    backend = "qmt_poll"

    def __init__(self, ts_codes: Sequence[str], poll_interval: float = 1.0, dry_run: bool = False):
        self._ts_codes = _normalize_codes(ts_codes)
        self._poll_interval = max(float(poll_interval), 0.2)
        self._dry_run = dry_run
        self._pending: deque[TickSnapshot] = deque()
        self._next_due = 0.0

    def _fetch_once(self) -> None:
        if not self._ts_codes:
            return

        from skills.SupremeFormless.qmt.qmt_trader import QMTTrader

        trader = QMTTrader(dry_run=self._dry_run)
        try:
            trader.connect()
            positions = trader.query_positions()
        except Exception as exc:
            logger.warning("QMT tick fallback 查询失败: %s", exc)
            return
        finally:
            trader.disconnect()

        by_code: dict[str, dict[str, Any]] = {}
        for pos in positions:
            raw_code = pos.get("ts_code") or pos.get("symbol") or pos.get("code")
            normalized = normalize_ts_code(str(raw_code)) if raw_code else None
            if normalized:
                by_code[normalized] = pos

        for ts_code in self._ts_codes:
            pos = by_code.get(ts_code)
            if not pos:
                continue
            price = _extract_price(pos)
            if price <= 0:
                continue
            self._pending.append(
                TickSnapshot(
                    ts_code=ts_code,
                    price=price,
                    high=_extract_high(pos, price),
                    source=self.backend,
                    event_time=datetime.now(),
                    raw=dict(pos),
                )
            )

    def poll(self, timeout: float = 1.0) -> Optional[TickSnapshot]:
        deadline = time.monotonic() + max(float(timeout), 0.0)
        while True:
            if self._pending:
                return self._pending.popleft()

            now = time.monotonic()
            if now >= self._next_due:
                self._fetch_once()
                self._next_due = now + self._poll_interval
                continue

            remaining = min(self._next_due - now, max(0.0, deadline - now))
            if remaining <= 0:
                return None
            time.sleep(min(remaining, 0.2))


class XtquantTickStream(BaseTickStream):
    """xtquant 订阅流，优先使用 subscribe_quote，订阅失败时退化为快照轮询。"""

    backend = "xtquant"

    def __init__(self, ts_codes: Sequence[str], poll_interval: float = 1.0):
        self._ts_codes = _normalize_codes(ts_codes)
        self._poll_interval = max(float(poll_interval), 0.2)
        self._queue: queue.Queue[TickSnapshot] = queue.Queue()
        self._pending: deque[TickSnapshot] = deque()
        self._subscriptions: list[Any] = []
        self._xtdata = self._load_xtdata()
        self._next_snapshot_due = 0.0
        self._prime_stream()

    @staticmethod
    def _load_xtdata():
        from xtquant import xtdata

        return xtdata

    def _prime_stream(self) -> None:
        for snapshot in self._snapshot_ticks():
            self._pending.append(snapshot)
        self._subscribe_quotes()

    def _snapshot_ticks(self) -> list[TickSnapshot]:
        xtdata = self._xtdata
        last_error: Exception | None = None

        if hasattr(xtdata, "get_tick_data_seq"):
            fetch = getattr(xtdata, "get_tick_data_seq")
            attempts = [
                lambda: fetch(self._ts_codes),
                lambda: fetch(self._ts_codes, count=1),
                lambda: fetch(code_list=self._ts_codes, count=1),
            ]
            for attempt in attempts:
                try:
                    data = attempt()
                    snapshots = _normalize_tick_snapshots(data, "xtquant_seq")
                    if snapshots:
                        return snapshots
                except TypeError:
                    continue
                except Exception as exc:
                    last_error = exc

        if hasattr(xtdata, "get_full_tick"):
            try:
                data = xtdata.get_full_tick(self._ts_codes)
                snapshots = _normalize_tick_snapshots(data, "xtquant_full_tick")
                if snapshots:
                    return snapshots
            except Exception as exc:
                last_error = exc

        if hasattr(xtdata, "get_market_data_ex"):
            fetch = getattr(xtdata, "get_market_data_ex")
            attempts = [
                lambda: fetch([], self._ts_codes, period="tick", count=1),
                lambda: fetch(field_list=[], stock_list=self._ts_codes, period="tick", count=1),
            ]
            for attempt in attempts:
                try:
                    data = attempt()
                    snapshots = _normalize_tick_snapshots(data, "xtquant_market_data")
                    if snapshots:
                        return snapshots
                except TypeError:
                    continue
                except Exception as exc:
                    last_error = exc

        if last_error is not None:
            logger.warning("xtquant tick 快照获取失败: %s", last_error)
        return []

    def _handle_callback(self, payload: Any) -> None:
        for snapshot in _normalize_tick_snapshots(payload, "xtquant_subscribe"):
            self._queue.put(snapshot)

    def _subscribe_quotes(self) -> None:
        if not hasattr(self._xtdata, "subscribe_quote"):
            logger.warning("xtquant 不支持 subscribe_quote，退化为快照轮询")
            return

        subscribe = getattr(self._xtdata, "subscribe_quote")
        for ts_code in self._ts_codes:
            last_error: Exception | None = None
            attempts = [
                lambda: subscribe(stock_code=ts_code, period="tick", callback=self._handle_callback),
                lambda: subscribe(ts_code, period="tick", callback=self._handle_callback),
                lambda: subscribe(ts_code, "tick", "", "", 0, self._handle_callback),
                lambda: subscribe(ts_code, callback=self._handle_callback),
            ]
            for attempt in attempts:
                try:
                    subscription_id = attempt()
                    self._subscriptions.append(subscription_id)
                    last_error = None
                    break
                except TypeError:
                    continue
                except Exception as exc:
                    last_error = exc
                    break
            if last_error is not None:
                logger.warning("xtquant 订阅失败 ts_code=%s error=%s", ts_code, last_error)

        if not self._subscriptions:
            logger.warning("xtquant subscribe_quote 未建立任何订阅，退化为快照轮询")

    def poll(self, timeout: float = 1.0) -> Optional[TickSnapshot]:
        deadline = time.monotonic() + max(float(timeout), 0.0)
        while True:
            if self._pending:
                return self._pending.popleft()

            now = time.monotonic()
            if now >= self._next_snapshot_due:
                for snapshot in self._snapshot_ticks():
                    self._pending.append(snapshot)
                self._next_snapshot_due = now + self._poll_interval
                if self._pending:
                    continue

            queue_timeout = max(0.0, min(0.5, deadline - now))
            if queue_timeout <= 0:
                return None
            try:
                return self._queue.get(timeout=queue_timeout)
            except queue.Empty:
                if time.monotonic() >= deadline:
                    return None

    def close(self) -> None:
        if not self._subscriptions or not hasattr(self._xtdata, "unsubscribe_quote"):
            return
        unsubscribe = getattr(self._xtdata, "unsubscribe_quote")
        for subscription_id in self._subscriptions:
            try:
                unsubscribe(subscription_id)
            except Exception as exc:
                logger.debug("xtquant unsubscribe_quote 失败 id=%s error=%s", subscription_id, exc)
        self._subscriptions.clear()


def open_tick_stream(
    ts_codes: Sequence[str],
    *,
    backend: str = "auto",
    poll_interval: float = 1.0,
    dry_run: bool = False,
) -> BaseTickStream:
    """
    打开持仓行情流。

    backend:
    - auto: 优先 xtquant，失败后回落到 QMT sidecar 轮询
    - xtquant: 强制使用 xtquant，失败直接抛错
    - qmt: 强制使用 QMT sidecar 轮询
    """
    normalized_codes = _normalize_codes(ts_codes)
    mode = backend.strip().lower()
    if mode not in {"auto", "xtquant", "qmt"}:
        raise ValueError(f"unsupported tick backend: {backend}")

    if mode in {"auto", "xtquant"}:
        try:
            stream = XtquantTickStream(normalized_codes, poll_interval=poll_interval)
            logger.info("tick stream backend=%s codes=%s", stream.backend, ",".join(normalized_codes) or "NONE")
            return stream
        except Exception as exc:
            if mode == "xtquant":
                raise RuntimeError(f"xtquant tick stream 初始化失败: {exc}") from exc
            logger.warning("xtquant 不可用，回退到 QMT 轮询: %s", exc)

    stream = QMTPollingTickStream(normalized_codes, poll_interval=poll_interval, dry_run=dry_run)
    logger.info("tick stream backend=%s codes=%s", stream.backend, ",".join(normalized_codes) or "NONE")
    return stream


def fetch_qmt_positions(dry_run: bool = False) -> List[Dict[str, Any]]:
    """
    QMT 实盘已下线（2026-05-21），从 DB 读取持仓快照。

    兼容 preflight_check.py 和旧调用方。

    Args:
        dry_run: 模拟盘模式（默认 False，实际也会走 DB 只读）

    Returns:
        持仓列表，按 ts_code 排序
    """
    from skills.SupremeFormless.qmt.qmt_snapshot import get_positions_from_db

    logger.info("QMT 实盘已下线，从 DB 读取持仓快照（模拟盘模式）")
    return get_positions_from_db(status="holding" if not dry_run else "holding")

def enrich_positions_with_tracking(
    positions: List[Dict[str, Any]],
    conn,
) -> List[Dict[str, Any]]:
    """
    用 QMT 持仓的 ts_code 去 join DB 中的策略跟踪字段。

    从 sf.live_trading_pool 读取 peak_price、trailing_stop_price、signal_source、ma20/ma60 等，
    合并到 positions 中（QMT 数据优先，DB 只补跟踪字段）。

    注意：这里只从 DB 读取跟踪字段，不把 DB 当持仓真相源。
    """
    if not positions:
        return positions

    codes = [p["ts_code"] for p in positions]
    tracking_map: Dict[str, Dict[str, Any]] = {}

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ts_code,
                       COALESCE(peak_price, 0) as peak_price,
                       COALESCE(trailing_stop_price, 0) as trailing_stop_price,
                       COALESCE(signal_source, '') as signal_source,
                       ma20,
                       ma60,
                       bias20,
                       COALESCE(ma20_breach_days, 0) as ma20_breach_days,
                       COALESCE(ma_observe_only, TRUE) as ma_observe_only
                FROM sf.live_trading_pool
                WHERE ts_code = ANY(%s)
            """, (codes,))
            for row in cur.fetchall():
                tracking_map[row["ts_code"]] = {
                    "peak_price": float(row["peak_price"]) if str(row.get("peak_price", "nan")).lower() not in ("nan", "none", "null", "") else 0.0,
                    "trailing_stop_price": float(row["trailing_stop_price"] or 0),
                    "signal_source": str(row["signal_source"] or ""),
                    "ma20": float(row["ma20"]) if row["ma20"] is not None else None,
                    "ma60": float(row["ma60"]) if row["ma60"] is not None else None,
                    "bias20": float(row["bias20"]) if row["bias20"] is not None else None,
                    "ma20_breach_days": int(row["ma20_breach_days"] or 0),
                    "ma_observe_only": bool(row["ma_observe_only"]),
                }
    except Exception as e:
        logger.warning("DB 跟踪字段查询失败（非致命）: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass

    enriched: List[Dict[str, Any]] = []
    for pos in positions:
        p = dict(pos)
        tracking = tracking_map.get(p["ts_code"])
        if tracking:
            # peak_price: 取 QMT 现价和 DB 峰值的较大值
            db_peak = tracking["peak_price"]
            if db_peak > 0:
                p["peak_price"] = max(p["current_price"], db_peak)
            # trailing_stop_price: DB 中有值就用
            if tracking["trailing_stop_price"] > 0:
                p["trailing_stop_price"] = tracking["trailing_stop_price"]
            # signal_source: DB 有值就覆盖
            if tracking["signal_source"]:
                p["signal_source"] = tracking["signal_source"]
            for key in ("ma20", "ma60", "bias20", "ma20_breach_days", "ma_observe_only"):
                if tracking.get(key) is not None:
                    p[key] = tracking[key]
        enriched.append(p)

    return enriched


def get_qmt_cash(dry_run: bool = False) -> float:
    """
    QMT 实盘已下线（2026-05-21），从 sf.trade_records 内存汇总资金余额。
    """
    from skills.SupremeFormless.qmt.qmt_snapshot import get_cash_from_db

    logger.info("QMT 实盘已下线，从 sf.trade_records 计算资金余额（模拟盘模式）")
    cash = get_cash_from_db()
    return float(cash)


# =============================================================================
# 向后兼容别名（旧 SSH 函数名 → 新 DB 函数）
# =============================================================================

fetch_qmt_positions_ssh = fetch_qmt_positions
get_qmt_cash_ssh = get_qmt_cash
