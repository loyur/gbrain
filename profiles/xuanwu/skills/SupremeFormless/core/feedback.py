"""决策记录读写兼容层。

新回望事实层上线后，读取优先走 hindsight.v_legacy_decision_records；
JSONL 保留为迁移源和 DB 不可用时的 fallback。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4


DEFAULT_LOG_PATH = Path(__file__).resolve().parents[1] / "data" / "feedback_decisions.jsonl"

VALID_ACTIONS = {
    "observe",
    "buy",
    "sell",
    "hold",
    "avoid",
    "backtest",
    "stop_loss",
    "trailing_stop",
    "profit_take",
}
VALID_STRATEGY_TYPES = {
    "entry",
    "stop_loss",
    "trailing_stop",
    "profit_take",
    "observe",
    "backtest",
    "legacy",
}


def _normalize_trade_date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    if not text:
        return date.today().isoformat()
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt).date().isoformat()
        except ValueError:
            continue
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return date.today().isoformat()


def _to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_strategy_type(value: Any, action: str) -> str:
    text = str(value or "").strip().lower()
    if text in VALID_STRATEGY_TYPES:
        return text
    if action in {"stop_loss", "trailing_stop", "profit_take"}:
        return action
    if action in {"observe", "backtest"}:
        return action
    return "entry"


def _metadata_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
    metadata = dict(payload.get("metadata") or {})
    for key in ("hindsight_id", "artifact_score", "verified_score", "source_ref"):
        if key in payload and payload.get(key) is not None:
            metadata.setdefault(key, payload.get(key))
    if "hindsight_decision_id" in payload and payload.get("hindsight_decision_id") is not None:
        metadata.setdefault("hindsight_decision_id", payload.get("hindsight_decision_id"))
    return metadata


@dataclass
class DecisionRecord:
    """单次交易决策记录。"""

    decision_id: str = field(default_factory=lambda: str(uuid4()))
    trade_date: str = field(default_factory=lambda: date.today().isoformat())
    ts_code: str = ""
    action: str = "buy"
    planned_price: float = 0.0
    actual_price: float | None = None
    planned_shares: int = 0
    actual_shares: int | None = None
    reason: str = ""
    strategy_type: str = "entry"
    expected_trigger: str = ""
    actual_trigger: str = ""
    pnl: float | None = None
    pnl_pct: float | None = None
    holding_days: int | None = None
    expected_pnl: float | None = None
    expected_pnl_pct: float | None = None
    expected_holding_days: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.trade_date = _normalize_trade_date(self.trade_date)
        self.ts_code = str(self.ts_code or "").strip().upper()
        self.action = str(self.action or "buy").strip().lower()
        self.strategy_type = _normalize_strategy_type(self.strategy_type, self.action)
        self.reason = str(self.reason or "").strip()
        self.expected_trigger = str(self.expected_trigger or "").strip()
        self.actual_trigger = str(self.actual_trigger or "").strip()
        self.planned_price = float(self.planned_price or 0.0)
        self.actual_price = _to_float(self.actual_price)
        self.planned_shares = int(self.planned_shares or 0)
        self.actual_shares = _to_int(self.actual_shares)
        self.pnl = _to_float(self.pnl)
        self.pnl_pct = _to_float(self.pnl_pct)
        self.holding_days = _to_int(self.holding_days)
        self.expected_pnl = _to_float(self.expected_pnl)
        self.expected_pnl_pct = _to_float(self.expected_pnl_pct)
        self.expected_holding_days = _to_int(self.expected_holding_days)
        self.metadata = dict(self.metadata or {})

        if not self.ts_code:
            raise ValueError("ts_code is required")
        if self.action not in VALID_ACTIONS:
            raise ValueError(f"unsupported action: {self.action}")
        if self.strategy_type not in VALID_STRATEGY_TYPES:
            raise ValueError(f"unsupported strategy_type: {self.strategy_type}")
        if self.planned_shares < 0:
            raise ValueError("planned_shares must be >= 0")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "DecisionRecord":
        return cls(
            decision_id=str(payload.get("decision_id") or uuid4()),
            trade_date=payload.get("trade_date") or date.today().isoformat(),
            ts_code=payload.get("ts_code") or "",
            action=payload.get("action") or "buy",
            planned_price=payload.get("planned_price") or 0.0,
            actual_price=payload.get("actual_price"),
            planned_shares=payload.get("planned_shares") or 0,
            actual_shares=payload.get("actual_shares"),
            reason=payload.get("reason") or "",
            strategy_type=_normalize_strategy_type(payload.get("strategy_type"), str(payload.get("action") or "buy")),
            expected_trigger=payload.get("expected_trigger") or "",
            actual_trigger=payload.get("actual_trigger") or "",
            pnl=payload.get("pnl"),
            pnl_pct=payload.get("pnl_pct"),
            holding_days=payload.get("holding_days"),
            expected_pnl=payload.get("expected_pnl"),
            expected_pnl_pct=payload.get("expected_pnl_pct"),
            expected_holding_days=payload.get("expected_holding_days"),
            metadata=_metadata_from_payload(payload),
        )


class DecisionLogStore:
    """JSONL 决策日志仓库。"""

    def __init__(self, path: str | Path = DEFAULT_LOG_PATH) -> None:
        self.path = Path(path)

    def _ensure_parent(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> list[DecisionRecord]:
        if not self.path.exists():
            return []
        records: list[DecisionRecord] = []
        for raw_line in self.path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            records.append(DecisionRecord.from_dict(payload))
        return records

    def save_all(self, records: Iterable[DecisionRecord | dict[str, Any]]) -> list[DecisionRecord]:
        normalized = [
            record if isinstance(record, DecisionRecord) else DecisionRecord.from_dict(record)
            for record in records
        ]
        self._ensure_parent()
        content = "\n".join(
            json.dumps(record.to_dict(), ensure_ascii=False, default=str) for record in normalized
        )
        self.path.write_text(f"{content}\n" if content else "", encoding="utf-8")
        return normalized

    def upsert(self, record: DecisionRecord | dict[str, Any]) -> DecisionRecord:
        normalized = record if isinstance(record, DecisionRecord) else DecisionRecord.from_dict(record)
        records = self.load()
        replaced = False
        for idx, current in enumerate(records):
            if current.decision_id == normalized.decision_id:
                records[idx] = normalized
                replaced = True
                break
        if not replaced:
            records.append(normalized)
        self.save_all(records)
        return normalized

    def get(self, decision_id: str) -> DecisionRecord | None:
        target = str(decision_id or "").strip()
        if not target:
            return None
        for record in self.load():
            if record.decision_id == target:
                return record
        return None

    def query(
        self,
        *,
        ts_code: str | None = None,
        action: str | None = None,
        strategy_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[DecisionRecord]:
        records = self.load()
        base_code = str(ts_code or "").strip().upper()
        action_value = str(action or "").strip().lower()
        strategy_value = str(strategy_type or "").strip().lower()
        start_value = _normalize_trade_date(start_date) if start_date else None
        end_value = _normalize_trade_date(end_date) if end_date else None

        result: list[DecisionRecord] = []
        for record in records:
            if base_code and record.ts_code != base_code:
                continue
            if action_value and record.action != action_value:
                continue
            if strategy_value and record.strategy_type != strategy_value:
                continue
            if start_value and record.trade_date < start_value:
                continue
            if end_value and record.trade_date > end_value:
                continue
            result.append(record)
        return result


def _load_decisions_from_db() -> list[DecisionRecord]:
    try:
        from skills.SupremeFormless.core.hindsight import HindsightStore

        rows = HindsightStore().load_legacy_decision_records()
    except Exception:
        return []
    records: list[DecisionRecord] = []
    for row in rows:
        try:
            records.append(DecisionRecord.from_dict(row))
        except ValueError:
            continue
    return records


def load_decisions(path: str | Path = DEFAULT_LOG_PATH) -> list[DecisionRecord]:
    db_records = _load_decisions_from_db()
    if db_records:
        return db_records
    return DecisionLogStore(path).load()


def upsert_decision(
    record: DecisionRecord | dict[str, Any],
    path: str | Path = DEFAULT_LOG_PATH,
) -> DecisionRecord:
    return DecisionLogStore(path).upsert(record)


def query_decisions(path: str | Path = DEFAULT_LOG_PATH, **filters: Any) -> list[DecisionRecord]:
    records = load_decisions(path)
    return _filter_records(records, **filters)


def _filter_records(
    records: list[DecisionRecord],
    *,
    ts_code: str | None = None,
    action: str | None = None,
    strategy_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[DecisionRecord]:
    base_code = str(ts_code or "").strip().upper()
    action_value = str(action or "").strip().lower()
    strategy_value = str(strategy_type or "").strip().lower()
    start_value = _normalize_trade_date(start_date) if start_date else None
    end_value = _normalize_trade_date(end_date) if end_date else None

    result: list[DecisionRecord] = []
    for record in records:
        if base_code and record.ts_code != base_code:
            continue
        if action_value and record.action != action_value:
            continue
        if strategy_value and record.strategy_type != strategy_value:
            continue
        if start_value and record.trade_date < start_value:
            continue
        if end_value and record.trade_date > end_value:
            continue
        result.append(record)
    return result
