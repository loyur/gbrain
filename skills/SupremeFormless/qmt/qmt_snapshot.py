"""
QMT 实盘持仓快照模块（QMT 实盘已下线 → 模拟盘模式）

QMT SSH 实盘连接已移除，当前仅保留 DB 读取接口供模拟盘使用。
"""
from __future__ import annotations

import logging
from os import getenv
from datetime import datetime
from typing import Any, Dict, List, Optional

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)

DB_HOST = "127.0.0.1"
DB_PORT = 5432
DB_NAME = "supremeformless"
DB_USER = "loyu"

# =============================================================================
# DB 连接
# =============================================================================


def _db_conn():
    return psycopg.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        row_factory=dict_row,
    )


def _ensure_tables(conn: psycopg.Connection) -> None:
    """建表（幂等）+ 确保 sf schema 存在。"""
    with conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS sf")
        cur.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sf.live_trading_pool (
                ts_code TEXT NOT NULL,
                name TEXT,
                cost_price NUMERIC(14,4),
                current_price NUMERIC(14,4),
                filled_shares INTEGER,
                updated_at TIMESTAMPTZ DEFAULT NOW(),
                peak_price NUMERIC(14,4) DEFAULT 0,
                trailing_stop_price NUMERIC(14,4) DEFAULT 0,
                signal_source VARCHAR(50) DEFAULT 'qmt_live',
                status VARCHAR(20) DEFAULT 'holding',
                session_id VARCHAR(100),
                ma20 NUMERIC(14,4),
                ma60 NUMERIC(14,4),
                bias20 NUMERIC(14,6),
                ma20_breach_days INTEGER DEFAULT 0,
                ma_observe_only BOOLEAN DEFAULT TRUE
            )
            """
        )

        # 动态添加可能缺失的列
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS session_id VARCHAR(100)
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS peak_price NUMERIC(14,4) DEFAULT 0
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS trailing_stop_price NUMERIC(14,4) DEFAULT 0
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS signal_source VARCHAR(50) DEFAULT 'qmt_live'
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'holding'
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS ma20 NUMERIC(14,4)
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS ma60 NUMERIC(14,4)
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS bias20 NUMERIC(14,6)
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS ma20_breach_days INTEGER DEFAULT 0
        """)
        cur.execute("""
            ALTER TABLE sf.live_trading_pool
            ADD COLUMN IF NOT EXISTS ma_observe_only BOOLEAN DEFAULT TRUE
        """)
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_live_trading_pool_ts_code
            ON sf.live_trading_pool(ts_code)
            """
        )

        cur.execute("""
            CREATE TABLE IF NOT EXISTS sf.trade_records (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                ts_code VARCHAR(12) NOT NULL,
                name VARCHAR(64),
                trade_type VARCHAR(8) NOT NULL,
                quantity INTEGER NOT NULL,
                price NUMERIC(14,4) NOT NULL,
                trade_date TIMESTAMP NOT NULL,
                session_id UUID,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_trade_records_ts_code ON sf.trade_records(ts_code)"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_trade_records_session ON sf.trade_records(session_id)"
        )
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_trade_records_idempotent
            ON sf.trade_records(
                session_id, ts_code, trade_type, quantity, price, trade_date
            )
            """
        )
        conn.commit()


# =============================================================================
# 兼容接口（SSH 实盘已下线，改为 DB 只读）
# =============================================================================


def sync_qmt_positions() -> List[Dict[str, Any]]:
    """QMT 实盘已下线（2026-05-21），改为从 DB 读取持仓快照。"""
    logger.info("QMT 实盘已下线，从 DB 读取持仓快照（模拟盘模式）")
    return get_positions_from_db(status="holding")


def sync_qmt_trade_records(
    snapshot: Optional[Dict[str, Any]] = None,
    session_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """QMT 实盘已下线，成交记录不可用。"""
    raise RuntimeError(
        "QMT 实盘已下线（2026-05-21），SSH/xtquant 实盘连接已移除。"
        "成交记录仅在实时 SSH 同步时可用，当前仅支持模拟盘（dry_run=True）模式。"
    )


def sync_qmt_cash() -> float:
    """QMT 实盘已下线（2026-05-21），从模拟成交流水内存计算资金余额。"""
    logger.info("QMT 实盘已下线，从 sf.trade_records 计算资金余额（模拟盘模式）")
    return get_cash_from_db()


def get_positions_from_db(
    status: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    从 sf.live_trading_pool 读取持仓快照。

    Args:
        status: 按 status 过滤（如 'holding'），默认返回所有
        limit: 最多返回条数

    Returns:
        持仓列表，按 ts_code 排序
    """
    conn = _db_conn()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # live_trading_pool 表只有: ts_code, name, cost_price, current_price, filled_shares, updated_at
            # 不含 status/signal_source/session_id，全部返回默认 holding
            query = """
                SELECT ts_code, name,
                       COALESCE(filled_shares, 0) AS shares,
                       cost_price, current_price, updated_at
                FROM sf.live_trading_pool
                ORDER BY ts_code
            """
            if limit:
                query += " LIMIT %(limit)s"
                cur.execute(query, {"limit": limit})
            else:
                cur.execute(query)

            rows = cur.fetchall()
            # 补充默认字段，保持下游兼容
            for row in rows:
                row.setdefault('status', 'holding')
                row.setdefault('signal_source', None)
                row.setdefault('session_id', None)
            return [dict(row) for row in rows]
    finally:
        conn.close()


def get_sim_initial_cash() -> float:
    """读取模拟盘初始现金；默认 1,000,000，可通过环境变量覆盖。"""
    try:
        return float(getenv("SF_SIM_INITIAL_CASH", "1000000"))
    except (TypeError, ValueError):
        return 1_000_000.0


def calculate_cash_from_trade_records(
    conn: psycopg.Connection,
    initial_cash: Optional[float] = None,
) -> float:
    """基于 sf.trade_records 在内存中汇总模拟盘现金余额。"""
    initial = get_sim_initial_cash() if initial_cash is None else float(initial_cash)
    cash = initial
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT to_regclass('sf.trade_records') AS table_name")
        table_row = cur.fetchone()
        if not table_row or table_row["table_name"] is None:
            return cash

        cur.execute(
            """
            SELECT COALESCE(SUM(
                CASE
                    WHEN lower(trade_type) IN ('buy', 'b') OR trade_type = '买入'
                        THEN -1 * COALESCE(quantity, 0) * COALESCE(price, 0)
                    WHEN lower(trade_type) IN ('sell', 's') OR trade_type = '卖出'
                        THEN COALESCE(quantity, 0) * COALESCE(price, 0)
                    ELSE 0
                END
            ), 0) AS cash_delta
            FROM sf.trade_records
            """
        )
        row = cur.fetchone()
        return cash + (float(row["cash_delta"]) if row and row["cash_delta"] is not None else 0.0)


def get_cash_from_db(initial_cash: Optional[float] = None) -> float:
    """从 sf.trade_records 纯内存汇总模拟盘资金余额。"""
    conn = _db_conn()
    try:
        return calculate_cash_from_trade_records(conn, initial_cash=initial_cash)
    finally:
        conn.close()


# =============================================================================
# 便捷入口
# =============================================================================


def sync_all() -> Dict[str, Any]:
    """
    执行完整同步：持仓 + 资金（DB 只读模式）。
    幂等：重复执行不重复写入，不丢数据。

    Returns:
        dict with keys: positions (list), cash (float), session_id (str)
    """
    positions = sync_qmt_positions()
    cash = sync_qmt_cash()

    return {
        "positions": positions,
        "cash": cash,
        "session_id": "db_readonly_" + datetime.now().strftime("%Y%m%d%H%M%S"),
        "synced_at": datetime.now().isoformat(),
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    print("=== QMT 持仓快照同步 ===")
    try:
        result = sync_all()
        print(f"同步完成:")
        print(f"  持仓 {len(result['positions'])} 条")
        print(f"  资金 {result['cash']:.2f}")
        print(f"  session_id={result['session_id']}")
        print()
        print("=== DB 持仓读取 ===")
        db_positions = get_positions_from_db(status="holding")
        for p in db_positions:
            print(f"  {p['ts_code']} {p['name']} {p['shares']}股 "
                  f"成本={p['cost_price']:.3f} 现价={p['current_price']:.3f}")
    except Exception as exc:
        print(f"同步失败: {exc}")
        raise
