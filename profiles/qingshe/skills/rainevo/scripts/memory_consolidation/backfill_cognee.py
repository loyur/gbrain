#!/usr/bin/env python3
"""
backfill_cognee.py — 历史持仓快照 + 辩论结果回填到 cognee 图谱

从 PostgreSQL 和 memory/debate/results/*.md 读取历史数据，
调用 positions_to_datapoint.py 的转换逻辑，批量写入 cognee 图谱。

Usage:
  # Dry run（只输出不写入 cognee）
  python3 skills/rainevo/scripts/memory_consolidation/backfill_cognee.py --dry-run

  # 指定起始日期
  python3 skills/rainevo/scripts/memory_consolidation/backfill_cognee.py --from-date 2026-04-01

  # 实际回填
  python3 skills/rainevo/scripts/memory_consolidation/backfill_cognee.py --from-date 2026-04-01

  # 只回填辩论结果
  python3 skills/rainevo/scripts/memory_consolidation/backfill_cognee.py --debate-only --dry-run

  # 只回填持仓快照
  python3 skills/rainevo/scripts/memory_consolidation/backfill_cognee.py --positions-only --dry-run

依赖:
  cognee: dxwx/.venv-cognee/bin/python
  psycopg: workspace .venv

路径:
  /Users/loyuruan/.hermes/workspace/skills/rainevo/scripts/memory_consolidation/backfill_cognee.py
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ── 路径配置 ─────────────────────────────────────────────────────────────────

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
_COGNEE_VENV_PYTHON = _WORKSPACE_ROOT / "skills" / "SupremeFormless" / "venv" / "bin" / "python"
_DEBATE_RESULTS_DIR = _WORKSPACE_ROOT / "memory" / "debate" / "results"
_ENV_FILE = _WORKSPACE_ROOT / "skills" / "dayinxisheng" / ".env"

# Add workspace to path for DB access
if str(_WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(_WORKSPACE_ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
LOGGER = logging.getLogger("backfill_cognee")


# ── 数据源: PostgreSQL ───────────────────────────────────────────────────────

def _get_db_connection():
    """获取 PostgreSQL 连接。"""
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        LOGGER.error("psycopg 未安装，无法从 DB 读取。")
        return None

    from dotenv import load_dotenv
    load_dotenv(_ENV_FILE)

    return psycopg.connect(
        host=os.environ.get("DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("DB_PORT", "5432")),
        dbname=os.environ.get("DB_NAME", "supremeformless"),
        user=os.environ.get("DB_USER", "loyu"),
        row_factory=dict_row,
    )


def fetch_daily_snapshots(from_date: str, to_date: str) -> List[Dict[str, Any]]:
    """从 portfolio_snapshot_daily 表获取每日持仓快照。"""
    conn = _get_db_connection()
    if conn is None:
        return []

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT snapshot_date, ts_code, name, quantity,
                       cost_price, current_price, market_value, position_weight
                FROM public.portfolio_snapshot_daily
                WHERE snapshot_date >= %s AND snapshot_date <= %s
                ORDER BY snapshot_date, ts_code
            """, (from_date, to_date))
            rows = cur.fetchall()
            LOGGER.info("portfolio_snapshot_daily: %d rows (%s ~ %s)",
                        len(rows), from_date, to_date)
            return [dict(row) for row in rows]
    finally:
        conn.close()


def fetch_trade_operations(from_date: str, to_date: str) -> List[Dict[str, Any]]:
    """从 stock_operation_log 表获取交易操作记录。"""
    conn = _get_db_connection()
    if conn is None:
        return []

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT trade_time, ts_code, name, operation_type,
                       shares, price, cost_before, cost_after,
                       shares_before, shares_after, realized_pnl
                FROM public.stock_operation_log
                WHERE DATE(trade_time) >= %s AND DATE(trade_time) <= %s
                ORDER BY trade_time, ts_code
            """, (from_date, to_date))
            rows = cur.fetchall()
            LOGGER.info("stock_operation_log: %d rows (%s ~ %s)",
                        len(rows), from_date, to_date)
            return [dict(row) for row in rows]
    finally:
        conn.close()


def fetch_trade_reviews() -> List[Dict[str, Any]]:
    """从 trade_review 表获取交易复盘记录。"""
    conn = _get_db_connection()
    if conn is None:
        return []

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ts_code, stock_name, status,
                       buy_date, sell_date, holding_days,
                       entry_price, exit_price,
                       expected_return_pct, actual_return_pct,
                       max_gain_pct, max_drawdown_pct, win,
                       buy_reason, sell_reason,
                       expected_vs_actual, improvement_suggestion
                FROM public.trade_review
                ORDER BY buy_date, ts_code
            """)
            rows = cur.fetchall()
            LOGGER.info("trade_review: %d rows", len(rows))
            return [dict(row) for row in rows]
    finally:
        conn.close()


# ── 数据源: 辩论结果文件 ────────────────────────────────────────────────────

def parse_debate_file(filepath: Path) -> Dict[str, Any]:
    """解析单个辩论结果 Markdown 文件。"""
    text = filepath.read_text(encoding="utf-8")
    if not text.strip():
        return {}

    result: Dict[str, Any] = {
        "source_file": filepath.name,
        "date": filepath.stem,  # e.g., "20260408"
        "generated_at": "",
        "holdings_count": 0,
        "candidates_count": 0,
        "holding_debates": [],
        "candidate_debates": [],
    }

    # Extract metadata
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("- 生成时间:"):
            result["generated_at"] = line.split(":", 1)[1].strip()
        elif line.startswith("- 持仓标的数:"):
            try:
                result["holdings_count"] = int(line.split(":")[1].strip())
            except (ValueError, IndexError):
                pass
        elif line.startswith("- 候选标的数:"):
            try:
                result["candidates_count"] = int(line.split(":")[1].strip())
            except (ValueError, IndexError):
                pass

    # Extract holding debate summaries (table rows)
    in_holding_table = False
    in_candidate_table = False
    for line in text.splitlines():
        stripped = line.strip()
        if "持仓辩论摘要" in stripped:
            in_holding_table = True
            in_candidate_table = False
            continue
        if "候选股辩论摘要" in stripped:
            in_holding_table = False
            in_candidate_table = True
            continue
        if stripped.startswith("## ") and ("辩论详细报告" not in stripped):
            in_holding_table = False
            in_candidate_table = False
            continue

        if in_holding_table and stripped.startswith("|") and "---" not in stripped:
            cells = [c.strip() for c in stripped.split("|")[1:-1]]
            if len(cells) >= 7 and cells[0] not in ("标的", "---"):
                result["holding_debates"].append({
                    "name": cells[0],
                    "source": cells[1],
                    "price": cells[2],
                    "cost": cells[3],
                    "weight": cells[4],
                    "divergence": cells[5],
                    "conclusion": cells[6],
                    "score": cells[7] if len(cells) > 7 else "",
                })

        if in_candidate_table and stripped.startswith("|") and "---" not in stripped:
            cells = [c.strip() for c in stripped.split("|")[1:-1]]
            if len(cells) >= 7 and cells[0] not in ("标的", "---"):
                result["candidate_debates"].append({
                    "code": cells[0],
                    "source": cells[1],
                    "price": cells[2],
                    "conclusion": cells[6],
                    "score": cells[7] if len(cells) > 7 else "",
                })

    return result


def fetch_debate_results(from_date: str) -> List[Dict[str, Any]]:
    """从 memory/debate/results/ 目录读取辩论结果文件。"""
    if not _DEBATE_RESULTS_DIR.exists():
        LOGGER.warning("辩论结果目录不存在: %s", _DEBATE_RESULTS_DIR)
        return []

    # Convert from_date (YYYY-MM-DD) to YYYYMMDD for filename matching
    from_yyyymmdd = from_date.replace("-", "")

    results: List[Dict[str, Any]] = []
    for md_file in sorted(_DEBATE_RESULTS_DIR.glob("*.md")):
        stem = md_file.stem  # e.g., "20260408"
        if stem < from_yyyymmdd:
            continue
        parsed = parse_debate_file(md_file)
        if parsed:
            results.append(parsed)

    LOGGER.info("辩论结果文件: %d files (from %s)", len(results), from_date)
    return results


# ── 转换为 cognee 文档 ──────────────────────────────────────────────────────

def snapshot_to_cognee_doc(row: Dict[str, Any]) -> str:
    """将持仓快照行转换为 cognee 文档。"""
    dt = str(row.get("snapshot_date", ""))
    code = row.get("ts_code", "")
    name = row.get("name", "")
    qty = row.get("quantity", 0)
    cost = row.get("cost_price", 0)
    current = row.get("current_price", 0)
    mv = row.get("market_value", 0)
    weight = row.get("position_weight", 0)

    profit_pct = 0.0
    if cost and cost > 0:
        profit_pct = ((current - cost) / cost) * 100

    return (
        f"持仓快照 [{dt}]\n"
        f"股票代码: {code}\n"
        f"股票名称: {name}\n"
        f"持仓数量: {qty} 股\n"
        f"成本价: {cost}\n"
        f"现价: {current}\n"
        f"盈亏比例: {profit_pct:.2f}%\n"
        f"市值: {mv}\n"
        f"仓位权重: {weight:.2f}%\n"
        f"数据来源: portfolio_snapshot_daily"
    )


def trade_to_cognee_doc(row: Dict[str, Any]) -> str:
    """将交易操作记录转换为 cognee 文档。"""
    dt = str(row.get("trade_time", ""))
    code = row.get("ts_code", "")
    name = row.get("name", "")
    op = row.get("operation_type", "")
    shares = row.get("shares", 0)
    price = row.get("price", 0)
    pnl = row.get("realized_pnl")

    doc = (
        f"交易记录 [{dt}]\n"
        f"股票代码: {code}\n"
        f"股票名称: {name}\n"
        f"操作: {op}\n"
        f"数量: {shares} 股\n"
        f"价格: {price}\n"
    )
    if pnl is not None:
        doc += f"已实现盈亏: {pnl}\n"
    doc += "数据来源: stock_operation_log"
    return doc


def review_to_cognee_doc(row: Dict[str, Any]) -> str:
    """将交易复盘记录转换为 cognee 文档。"""
    code = row.get("ts_code", "")
    name = row.get("stock_name", "")
    status = row.get("status", "")
    buy_date = str(row.get("buy_date", ""))
    sell_date = str(row.get("sell_date", ""))
    holding_days = row.get("holding_days", 0)
    entry_price = row.get("entry_price", 0)
    exit_price = row.get("exit_price", 0)
    expected_ret = row.get("expected_return_pct")
    actual_ret = row.get("actual_return_pct")
    win = row.get("win")
    buy_reason = row.get("buy_reason", "") or ""
    sell_reason = row.get("sell_reason", "") or ""
    improvement = row.get("improvement_suggestion", "") or ""

    doc = (
        f"交易复盘 [{code} {name}]\n"
        f"状态: {status}\n"
        f"买入日期: {buy_date}\n"
        f"卖出日期: {sell_date}\n"
        f"持有天数: {holding_days}\n"
        f"入场价: {entry_price}\n"
        f"出场价: {exit_price}\n"
    )
    if expected_ret is not None:
        doc += f"预期收益: {expected_ret}%\n"
    if actual_ret is not None:
        doc += f"实际收益: {actual_ret}%\n"
    if win is not None:
        doc += f"盈利: {'是' if win else '否'}\n"
    if buy_reason:
        doc += f"买入理由: {buy_reason}\n"
    if sell_reason:
        doc += f"卖出理由: {sell_reason}\n"
    if improvement:
        doc += f"改进建议: {improvement}\n"
    doc += "数据来源: trade_review"
    return doc


def debate_to_cognee_doc(parsed: Dict[str, Any]) -> str:
    """将辩论结果转换为 cognee 文档。"""
    dt = parsed.get("date", "")
    lines = [
        f"晨会辩论报告 [{dt}]",
        f"生成时间: {parsed.get('generated_at', '')}",
        f"持仓标的数: {parsed.get('holdings_count', 0)}",
        f"候选标的数: {parsed.get('candidates_count', 0)}",
    ]

    if parsed.get("holding_debates"):
        lines.append("\n持仓辩论摘要:")
        for h in parsed["holding_debates"]:
            lines.append(f"  {h['name']}: 结论={h['conclusion']} 净分={h['score']}")

    if parsed.get("candidate_debates"):
        lines.append("\n候选股辩论摘要:")
        for c in parsed["candidate_debates"]:
            lines.append(f"  {c['code']}: 结论={c['conclusion']} 净分={c['score']}")

    lines.append(f"\n数据来源: {parsed.get('source_file', '')}")
    return "\n".join(lines)


# ── cognee 写入 ──────────────────────────────────────────────────────────────

def write_to_cognee(documents: List[str], dataset_name: str, dry_run: bool = False) -> Dict[str, Any]:
    """将文档列表批量写入 cognee 知识图谱。"""
    if dry_run:
        LOGGER.info("[DRY-RUN] 将写入 %d 个文档到 cognee (dataset=%s)",
                     len(documents), dataset_name)
        for i, doc in enumerate(documents[:3]):
            preview = doc[:100] + "..." if len(doc) > 100 else doc
            LOGGER.info("[DRY-RUN]   doc[%d]: %s", i, preview.replace("\n", " | "))
        if len(documents) > 3:
            LOGGER.info("[DRY-RUN]   ... and %d more", len(documents) - 3)
        return {"ok": True, "dry_run": True, "documents": len(documents)}

    if not _COGNEE_VENV_PYTHON.exists():
        return {"ok": False, "error": f"cognee venv not found: {_COGNEE_VENV_PYTHON}"}

    import subprocess
    import tempfile

    # 将 documents JSON 写入临时文件，避免在代码字符串中嵌入数据导致 SyntaxError
    temp_fd, temp_path = tempfile.mkstemp(suffix='.json', prefix='cognee_backfill_')
    try:
        with os.fdopen(temp_fd, 'w', encoding='utf-8') as f:
            json.dump(documents, f, ensure_ascii=False)

        # 子进程脚本：从临时文件读取数据，接收 dataset_name 作为第二个参数
        script = '''
import asyncio
import json
import sys

async def main():
    import cognee

    payload_path = sys.argv[1]
    dataset_name = sys.argv[2]

    with open(payload_path, "r", encoding="utf-8") as f:
        documents = json.load(f)
    print(f"Adding {len(documents)} documents to cognee...", file=sys.stderr)

    for doc in documents:
        await cognee.add(doc, dataset_name)

    print("Running cognify...", file=sys.stderr)
    await cognee.cognify()
    print(json.dumps({"ok": True, "documents_added": len(documents)}))

asyncio.run(main())
'''

        result = subprocess.run(
            [str(_COGNEE_VENV_PYTHON), "-c", script, temp_path, dataset_name],
            capture_output=True,
            text=True,
            timeout=300,
            cwd=str(_WORKSPACE_ROOT),
            env={**os.environ, "PYTHONPATH": str(_WORKSPACE_ROOT)},
        )
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass

    if result.stderr:
        LOGGER.info("cognee stderr: %s", result.stderr[:500])

    if result.returncode != 0:
        error_msg = result.stderr[:500] if result.stderr else "unknown error"
        return {"ok": False, "error": error_msg}

    try:
        return json.loads(result.stdout.strip())
    except json.JSONDecodeError:
        return {"ok": True, "raw_output": result.stdout[:500]}


# ── 主流程 ──────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="历史持仓快照 + 辩论结果回填到 cognee 图谱",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--from-date", type=str, default="2026-04-01",
        help="起始日期 (YYYY-MM-DD), default: 2026-04-01",
    )
    parser.add_argument(
        "--to-date", type=str, default="",
        help="结束日期 (YYYY-MM-DD), default: today",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="只输出转换结果，不写入 cognee",
    )
    parser.add_argument(
        "--positions-only", action="store_true",
        help="只回填持仓数据（跳过辩论结果）",
    )
    parser.add_argument(
        "--debate-only", action="store_true",
        help="只回填辩论结果（跳过持仓数据）",
    )
    parser.add_argument(
        "--output-json", type=str,
        help="输出转换结果到 JSON 文件",
    )

    args = parser.parse_args()

    to_date = args.to_date or datetime.now().strftime("%Y-%m-%d")
    from_date = args.from_date

    # Validate dates
    try:
        datetime.strptime(from_date, "%Y-%m-%d")
        datetime.strptime(to_date, "%Y-%m-%d")
    except ValueError:
        LOGGER.error("日期格式错误，请使用 YYYY-MM-DD")
        sys.exit(1)

    all_documents: List[str] = []
    all_output: List[Dict[str, Any]] = []

    # ── 持仓数据回填 ────────────────────────────────────────────────────────
    if not args.debate_only:
        LOGGER.info("=" * 60)
        LOGGER.info("Phase 1: 持仓数据回填 (%s ~ %s)", from_date, to_date)
        LOGGER.info("=" * 60)

        # 1. portfolio_snapshot_daily
        snapshots = fetch_daily_snapshots(from_date, to_date)
        for row in snapshots:
            doc = snapshot_to_cognee_doc(row)
            all_documents.append(doc)
            all_output.append({"type": "snapshot", "date": str(row.get("snapshot_date", "")),
                               "code": row.get("ts_code", ""), "doc_preview": doc[:80]})

        # 2. stock_operation_log (reconstruct daily positions from trades)
        trades = fetch_trade_operations(from_date, to_date)
        for row in trades:
            doc = trade_to_cognee_doc(row)
            all_documents.append(doc)
            all_output.append({"type": "trade", "date": str(row.get("trade_time", "")),
                               "code": row.get("ts_code", ""), "doc_preview": doc[:80]})

        # 3. trade_review
        reviews = fetch_trade_reviews()
        for row in reviews:
            doc = review_to_cognee_doc(row)
            all_documents.append(doc)
            all_output.append({"type": "review", "code": row.get("ts_code", ""),
                               "doc_preview": doc[:80]})

    # ── 辩论结果回填 ────────────────────────────────────────────────────────
    if not args.positions_only:
        LOGGER.info("=" * 60)
        LOGGER.info("Phase 2: 辩论结果回填 (from %s)", from_date)
        LOGGER.info("=" * 60)

        debates = fetch_debate_results(from_date)
        for parsed in debates:
            doc = debate_to_cognee_doc(parsed)
            all_documents.append(doc)
            all_output.append({"type": "debate", "date": parsed.get("date", ""),
                               "holdings": parsed.get("holdings_count", 0),
                               "candidates": parsed.get("candidates_count", 0),
                               "doc_preview": doc[:80]})

    # ── 汇总 ────────────────────────────────────────────────────────────────
    LOGGER.info("=" * 60)
    LOGGER.info("汇总: 共 %d 个文档待写入 cognee", len(all_documents))

    type_counts: Dict[str, int] = {}
    for item in all_output:
        t = item.get("type", "unknown")
        type_counts[t] = type_counts.get(t, 0) + 1
    for t, cnt in sorted(type_counts.items()):
        LOGGER.info("  %s: %d", t, cnt)

    if not all_documents:
        LOGGER.warning("无数据可回填")
        sys.exit(0)

    # ── 输出到 JSON ─────────────────────────────────────────────────────────
    if args.output_json:
        output_path = Path(args.output_json)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(all_output, f, ensure_ascii=False, indent=2)
        LOGGER.info("转换结果已写入: %s", output_path)

    # ── 写入 cognee ─────────────────────────────────────────────────────────
    if args.dry_run:
        LOGGER.info("\n🧪 Dry run 模式，跳过 cognee 写入")
        LOGGER.info("要实际写入，去掉 --dry-run 参数")
    else:
        LOGGER.info("\n🚀 写入 cognee (%d documents)...", len(all_documents))
        result = write_to_cognee(all_documents, "backfill_historical", dry_run=False)
        if result.get("ok"):
            LOGGER.info("✅ cognee 写入成功: %s documents",
                        result.get("documents_added", "?"))
        else:
            LOGGER.error("❌ cognee 写入失败: %s", result.get("error", "unknown"))
            sys.exit(1)


if __name__ == "__main__":
    main()
