#!/usr/bin/env python3
"""
positions_to_datapoint.py — QMT 持仓快照 → cognee DataPoint 转换

将 QMT 实盘持仓数据从 DB / JSON 转化为 cognee DataPoint，
调用 cognee.add() + cognee.cognify() 写入知识图谱。

Usage:
  # 从 DB 读取最新持仓并转换
  python3 skills/rainevo/scripts/memory_consolidation/positions_to_datapoint.py --from-db

  # 从 JSON 文件读取持仓
  python3 skills/rainevo/scripts/memory_consolidation/positions_to_datapoint.py --from-json /path/to/positions.json

  # 指定日期
  python3 skills/rainevo/scripts/memory_consolidation/positions_to_datapoint.py --from-db --date 2026-04-18

  # Dry run（不写入 cognee，只打印转换结果）
  python3 skills/rainevo/scripts/memory_consolidation/positions_to_datapoint.py --from-db --dry-run

依赖:
  cognee: dxwx/.venv-cognee/bin/python
  psycopg (for --from-db): workspace .venv

路径:
  /Users/loyuruan/.hermes/workspace/skills/rainevo/scripts/memory_consolidation/positions_to_datapoint.py
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, date
from pathlib import Path
from typing import Any, Dict, List, Optional

# ── 路径配置 ─────────────────────────────────────────────────────────────────

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
_COGNEE_VENV_PYTHON = _WORKSPACE_ROOT / "skills" / "SupremeFormless" / "venv" / "bin" / "python"

# Add workspace to path for DB access
if str(_WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(_WORKSPACE_ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
LOGGER = logging.getLogger("positions_to_datapoint")


# ── DataPoint Schema ─────────────────────────────────────────────────────────

class StockHoldingDataPoint:
    """
    QMT 持仓快照的 DataPoint schema。

    对应 cognee 的 DataPoint 抽象，用于知识图谱构建。

    Fields:
        stock_code: 标准化股票代码 (e.g., 600000.SH)
        stock_name: 股票名称
        quantity: 持仓数量（股）
        avg_cost: 持仓成本价
        current_price: 当前价格
        sector: 所属板块（从 ts_code 推断）
        strategy: 策略标识 (持仓股票池 / 实盘股票池 / 观察池)
        date: 快照日期
        signal_source: 信号来源
        status: 持仓状态
    """

    def __init__(
        self,
        stock_code: str,
        stock_name: str,
        quantity: int,
        avg_cost: float,
        current_price: float = 0.0,
        sector: str = "",
        strategy: str = "实盘股票池",
        date: str = "",
        signal_source: str = "qmt_live",
        status: str = "holding",
    ):
        self.stock_code = stock_code
        self.stock_name = stock_name
        self.quantity = quantity
        self.avg_cost = avg_cost
        self.current_price = current_price
        self.sector = sector
        self.strategy = strategy
        self.date = date or datetime.now().strftime("%Y-%m-%d")
        self.signal_source = signal_source
        self.status = status

    def _infer_sector(self) -> str:
        """从 ts_code 推断板块。"""
        code = self.stock_code.split(".")[0]
        if code.startswith(("600", "601", "603", "605")):
            return "主板-沪市"
        if code.startswith("688"):
            return "科创板"
        if code.startswith(("000", "001", "002", "003")):
            return "主板-深市"
        if code.startswith("300", "301"):
            return "创业板"
        if code.startswith(("83", "87")):
            return "北交所"
        return "未知"

    def to_cognee_document(self) -> str:
        """转换为 cognee 可消费的文档文本。"""
        self.sector = self._infer_sector()
        profit_pct = 0.0
        if self.avg_cost > 0:
            profit_pct = ((self.current_price - self.avg_cost) / self.avg_cost) * 100

        doc = (
            f"持仓快照 [{self.date}]\n"
            f"股票代码: {self.stock_code}\n"
            f"股票名称: {self.stock_name}\n"
            f"持仓数量: {self.quantity} 股\n"
            f"成本价: {self.avg_cost:.3f}\n"
            f"现价: {self.current_price:.3f}\n"
            f"盈亏比例: {profit_pct:.2f}%\n"
            f"板块: {self.sector}\n"
            f"策略: {self.strategy}\n"
            f"信号来源: {self.signal_source}\n"
            f"状态: {self.status}"
        )
        return doc

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典。"""
        self.sector = self._infer_sector()
        return {
            "stock_code": self.stock_code,
            "stock_name": self.stock_name,
            "quantity": self.quantity,
            "avg_cost": self.avg_cost,
            "current_price": self.current_price,
            "sector": self.sector,
            "strategy": self.strategy,
            "date": self.date,
            "signal_source": self.signal_source,
            "status": self.status,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


# ── 数据源读取 ───────────────────────────────────────────────────────────────

def read_positions_from_db(target_date: Optional[str] = None) -> List[Dict[str, Any]]:
    """从 PostgreSQL 读取 QMT 持仓数据。"""
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        LOGGER.error("psycopg 未安装，无法从 DB 读取。请安装: pip install psycopg")
        return []

    from dotenv import load_dotenv
    load_dotenv(_WORKSPACE_ROOT / "skills" / "dayinxisheng" / ".env")

    conn_params = {
        "host": os.environ.get("DB_HOST", "127.0.0.1"),
        "port": int(os.environ.get("DB_PORT", "5432")),
        "dbname": os.environ.get("DB_NAME", "supremeformless"),
        "user": os.environ.get("DB_USER", "loyu"),
        "row_factory": dict_row,
    }

    conn = psycopg.connect(**conn_params)
    try:
        with conn.cursor() as cur:
            if target_date:
                cur.execute(
                    """
                    SELECT ts_code, name,
                           COALESCE(filled_shares, 0) AS shares,
                           cost_price, current_price,
                           status, signal_source, updated_at
                    FROM sf.live_trading_pool
                    WHERE DATE(updated_at) = %(date)s
                    ORDER BY ts_code
                    """,
                    {"date": target_date},
                )
            else:
                cur.execute(
                    """
                    SELECT ts_code, name,
                           COALESCE(filled_shares, 0) AS shares,
                           cost_price, current_price,
                           status, signal_source, updated_at
                    FROM sf.live_trading_pool
                    WHERE status = 'holding'
                    ORDER BY ts_code
                    """,
                )
            rows = cur.fetchall()
            LOGGER.info("从 DB 读取 %d 条持仓记录 (date=%s)", len(rows), target_date or "today")
            return [dict(row) for row in rows]
    finally:
        conn.close()


def read_positions_from_json(file_path: str) -> List[Dict[str, Any]]:
    """从 JSON 文件读取持仓数据。"""
    path = Path(file_path).expanduser()
    if not path.exists():
        LOGGER.error("JSON 文件不存在: %s", path)
        return []

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Support both list and dict with "positions" key
    if isinstance(data, dict):
        positions = data.get("positions", data.get("data", {}).get("positions", []))
    elif isinstance(data, list):
        positions = data
    else:
        LOGGER.error("JSON 格式不支持: %s", type(data))
        return []

    LOGGER.info("从 JSON 读取 %d 条持仓记录", len(positions))
    return positions


# ── 转换逻辑 ─────────────────────────────────────────────────────────────────

def convert_to_datapoints(
    positions: List[Dict[str, Any]],
    strategy: str = "实盘股票池",
    target_date: str = "",
) -> List[StockHoldingDataPoint]:
    """将持仓数据转换为 StockHoldingDataPoint 列表。"""
    datapoints: List[StockHoldingDataPoint] = []

    for pos in positions:
        ts_code = (
            pos.get("ts_code")
            or pos.get("stock_code")
            or pos.get("code")
            or ""
        )
        name = pos.get("name") or pos.get("stock_name") or ts_code
        shares = int(pos.get("shares", 0) or pos.get("quantity", 0) or pos.get("volume", 0) or 0)
        cost = float(pos.get("cost_price", 0) or pos.get("avg_cost", 0) or pos.get("open_price", 0) or 0)
        current = float(pos.get("current_price", 0) or pos.get("last_price", 0) or 0)
        signal = pos.get("signal_source", "qmt_live")
        status = pos.get("status", "holding")

        if not ts_code or shares <= 0:
            continue

        dp = StockHoldingDataPoint(
            stock_code=ts_code,
            stock_name=name,
            quantity=shares,
            avg_cost=cost,
            current_price=current,
            strategy=strategy,
            date=target_date or datetime.now().strftime("%Y-%m-%d"),
            signal_source=signal,
            status=status,
        )
        datapoints.append(dp)

    LOGGER.info("转换得到 %d 个 DataPoint", len(datapoints))
    return datapoints


# ── cognee 写入 ──────────────────────────────────────────────────────────────

def write_to_cognee(datapoints: List[StockHoldingDataPoint]) -> Dict[str, Any]:
    """将 DataPoint 写入 cognee 知识图谱。

    使用 cognee V1 API: cognee.add() + cognee.cognify()
    """
    import subprocess

    if not _COGNEE_VENV_PYTHON.exists():
        return {"ok": False, "error": f"cognee venv not found: {_COGNEE_VENV_PYTHON}"}

    # Build the cognee ingestion script
    documents = [dp.to_cognee_document() for dp in datapoints]
    documents_json = json.dumps(documents, ensure_ascii=False)

    script = f"""
import asyncio
import json
import sys

async def main():
    import cognee

    documents = json.loads('''{documents_json}''')
    print(f"Adding {{len(documents)}} documents to cognee...", file=sys.stderr)

    for doc in documents:
        await cognee.add(doc, "position_snapshot")

    print("Running cognify...", file=sys.stderr)
    await cognee.cognify()
    print("{{\\"ok\\": true, \\"documents_added\\": {len(documents)}}}")

asyncio.run(main())
"""

    result = subprocess.run(
        [str(_COGNEE_VENV_PYTHON), "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=str(_WORKSPACE_ROOT),
        env={**os.environ, "PYTHONPATH": str(_WORKSPACE_ROOT)},
    )

    LOGGER.info("cognee stdout: %s", result.stdout[:500] if result.stdout else "(empty)")
    if result.stderr:
        LOGGER.info("cognee stderr: %s", result.stderr[:500])

    if result.returncode != 0:
        return {"ok": False, "error": result.stderr[:500] or "unknown error"}

    try:
        return json.loads(result.stdout.strip())
    except json.JSONDecodeError:
        return {"ok": True, "raw_output": result.stdout[:500]}


# ── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="QMT 持仓快照 → cognee DataPoint 转换")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--from-db", action="store_true", help="从 PostgreSQL DB 读取持仓")
    group.add_argument("--from-json", type=str, help="从 JSON 文件读取持仓")
    parser.add_argument("--date", type=str, default="", help="目标日期 (YYYY-MM-DD)")
    parser.add_argument("--strategy", type=str, default="实盘股票池", help="策略标识")
    parser.add_argument("--dry-run", action="store_true", help="只打印转换结果，不写入 cognee")
    parser.add_argument("--output-json", type=str, help="输出转换结果到 JSON 文件")

    args = parser.parse_args()

    # 1. 读取数据
    if args.from_db:
        positions = read_positions_from_db(args.date or None)
    else:
        positions = read_positions_from_json(args.from_json)

    if not positions:
        print("❌ 未读取到持仓数据")
        sys.exit(1)

    # 2. 转换
    target_date = args.date or datetime.now().strftime("%Y-%m-%d")
    datapoints = convert_to_datapoints(positions, strategy=args.strategy, target_date=target_date)

    if not datapoints:
        print("❌ 转换结果为空（可能所有记录 shares <= 0）")
        sys.exit(1)

    # 3. 输出转换结果
    print(f"✅ 转换得到 {len(datapoints)} 个 DataPoint:\n")
    for dp in datapoints:
        profit_pct = 0.0
        if dp.avg_cost > 0:
            profit_pct = ((dp.current_price - dp.avg_cost) / dp.avg_cost) * 100
        print(f"  {dp.stock_code} {dp.stock_name}: {dp.quantity}股 成本{dp.avg_cost:.3f} 现价{dp.current_price:.3f} 盈亏{profit_pct:+.2f}%")

    # 4. 可选: 输出到 JSON 文件
    if args.output_json:
        output_path = Path(args.output_json)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump([dp.to_dict() for dp in datapoints], f, ensure_ascii=False, indent=2)
        print(f"\n📄 转换结果已写入: {output_path}")

    # 5. 写入 cognee (非 dry-run)
    if not args.dry_run:
        print(f"\n🚀 写入 cognee ({len(datapoints)} documents)...")
        result = write_to_cognee(datapoints)
        if result.get("ok"):
            print(f"✅ cognee 写入成功: {result.get('documents_added', '?')} documents")
        else:
            print(f"❌ cognee 写入失败: {result.get('error', 'unknown')}")
            sys.exit(1)
    else:
        print(f"\n🧪 Dry run 模式，跳过 cognee 写入")


if __name__ == "__main__":
    main()
