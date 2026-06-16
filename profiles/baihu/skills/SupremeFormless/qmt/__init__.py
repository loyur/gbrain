"""QMT 交易平台模块（QMT 实盘已下线 → 模拟盘模式）。"""

from .sim_trader import QMTSimTrader

__all__ = [
    "QMTTrader",
    "QMTTraderSSH",
    "QMTSimTrader",
    "sync_qmt_positions",
    "sync_qmt_cash",
]


def __getattr__(name: str):
    """Lazy-load legacy QMT modules so sim scripts do not import psycopg eagerly."""
    if name in {"QMTTrader", "QMTTraderSSH"}:
        from .qmt_trader import QMTTrader, QMTTraderSSH

        return {"QMTTrader": QMTTrader, "QMTTraderSSH": QMTTraderSSH}[name]
    if name in {"sync_qmt_positions", "sync_qmt_cash"}:
        from .qmt_snapshot import sync_qmt_cash, sync_qmt_positions

        return {
            "sync_qmt_positions": sync_qmt_positions,
            "sync_qmt_cash": sync_qmt_cash,
        }[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
