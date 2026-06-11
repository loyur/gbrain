#!/usr/bin/env python3
"""
stock_trades 全量重建脚本
- 读取两个 Excel 文件
- 过滤申购类交易
- 映射字段并批量导入 PostgreSQL
- 统计实际交易成本
"""

import openpyxl
import psycopg
from datetime import datetime
from collections import Counter
import statistics

DB_CONFIG = {
    "host": "127.0.0.1",
    "port": 5432,
    "dbname": "supremeformless",
    "user": "postgres",
    # 无密码，本地信任认证
}

FILE1 = "/Users/loyuruan/.hermes/media/inbound/Table---4db48c57-0236-465d-bbb8-22e553f51967.xlsx"
FILE2 = "/Users/loyuruan/.hermes/media/inbound/Table_1713---39b6fb0b-09a0-4510-a0cc-2bd5be5cdbae.xlsx"

SKIP_TYPES = {"公开发行申购", "配售申购", "担保品转入", "担保品划入"}
BUY_TYPES = {"买入担保品", "融资开仓"}
SELL_TYPES = {"卖出担保品", "卖券还款"}


def market_suffix(market):
    """根据交易市场返回后缀"""
    market = str(market).strip()
    if market == "深圳A股":
        return ".SZ"
    elif market == "上海A股":
        return ".SH"
    else:
        return ""


def parse_excel(filepath):
    """解析 Excel，返回记录列表"""
    wb = openpyxl.load_workbook(filepath, data_only=True)
    ws = wb.active
    records = []
    headers = [cell.value for cell in ws[1]]
    # 打印表头用于调试
    print(f"[{filepath}] 表头: {headers}")

    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or not row[0]:
            continue
        row_dict = dict(zip(headers, row))
        records.append(row_dict)
    return records


def classify_trade_type(trade_category):
    """分类交易方向"""
    tc = str(trade_category).strip()
    if tc in SKIP_TYPES:
        return None
    elif tc in BUY_TYPES:
        return "BUY"
    elif tc in SELL_TYPES:
        return "SELL"
    else:
        # 兜底：根据"买入""卖出"关键词
        if "买入" in tc:
            return "BUY"
        elif "卖出" in tc:
            return "SELL"
        else:
            return None


def build_idempotency_key(r):
    """生成唯一键，避免重复导入"""
    # 使用：证券代码_成交日期_成交时间_委托编号_成交编号
    code = str(r.get("证券代码", "")).strip()
    date_str = str(r.get("成交日期", "")).strip()
    time_str = str(r.get("成交时间", "")).strip()
    order_no = str(r.get("委托编号", "")).strip()
    deal_no = str(r.get("成交编号", "")).strip()
    return f"{code}_{date_str}_{time_str}_{order_no}_{deal_no}"


def process_records(records):
    """处理记录，返回可插入的数据列表和跳过统计"""
    processed = []
    skipped = {"申购": 0, "其他": 0}

    for r in records:
        trade_category = r.get("交易类别", "")
        direction = classify_trade_type(trade_category)
        if direction is None:
            if str(trade_category).strip() in SKIP_TYPES:
                skipped["申购"] += 1
            else:
                skipped["其他"] += 1
            continue

        # 证券代码加后缀
        raw_code = str(r.get("证券代码", "")).strip()
        market = r.get("交易市场", "")
        suffix = market_suffix(market)
        code = raw_code + suffix
        ts_code = code  # ts_code 与 code 相同

        # 成交日期时间
        trade_date_raw = r.get("成交日期")
        trade_time_raw = r.get("成交时间")
        if isinstance(trade_date_raw, datetime):
            trade_date = trade_date_raw
        else:
            trade_date = datetime.strptime(str(trade_date_raw).strip(), "%Y-%m-%d")

        # 时间部分
        if trade_time_raw:
            if isinstance(trade_time_raw, datetime):
                trade_date = trade_date.replace(
                    hour=trade_time_raw.hour,
                    minute=trade_time_raw.minute,
                    second=trade_time_raw.second,
                )
            else:
                time_str = str(trade_time_raw).strip()
                if ":" in time_str:
                    h, m, s = map(int, time_str.split(":"))
                    trade_date = trade_date.replace(hour=h, minute=m, second=s)

        # 数值字段
        quantity = int(r.get("成交数量", 0))
        price = float(r.get("成交均价", 0))
        amount = float(r.get("成交金额", 0))
        commission = float(r.get("手续费", 0) or 0)
        stamp_tax = float(r.get("印花税", 0) or 0)
        transfer_fee = float(r.get("过户费", 0) or 0)

        # trade_type 映射
        if direction == "BUY":
            trade_type = "买入"
        else:
            trade_type = "卖出"

        idempotency_key = build_idempotency_key(r)

        processed.append({
            "code": code,
            "name": str(r.get("证券名称", "")).strip(),
            "trade_type": trade_type,
            "quantity": quantity,
            "price": price,
            "trade_date": trade_date,
            "notes": f"手续费:{commission},印花税:{stamp_tax},过户费:{transfer_fee},原交易类别:{trade_category}",
            "idempotency_key": idempotency_key,
            "ts_code": ts_code,
            "commission": commission,
            "stamp_tax": stamp_tax,
            "transfer_fee": transfer_fee,
            "amount": amount,
            "direction": direction,
            "market": str(market).strip(),
        })

    return processed, skipped


def insert_records(records):
    """批量插入数据库"""
    conn = psycopg.connect(**DB_CONFIG)
    cur = conn.cursor()

    insert_sql = """
    INSERT INTO public.stock_trades
    (code, name, trade_type, quantity, price, trade_date, notes, idempotency_key, ts_code)
    VALUES (%(code)s, %(name)s, %(trade_type)s, %(quantity)s, %(price)s,
            %(trade_date)s, %(notes)s, %(idempotency_key)s, %(ts_code)s)
    ON CONFLICT (idempotency_key) DO NOTHING
    """

    # 使用 executemany
    data = [
        {
            "code": r["code"],
            "name": r["name"],
            "trade_type": r["trade_type"],
            "quantity": r["quantity"],
            "price": r["price"],
            "trade_date": r["trade_date"],
            "notes": r["notes"],
            "idempotency_key": r["idempotency_key"],
            "ts_code": r["ts_code"],
        }
        for r in records
    ]

    cur.executemany(insert_sql, data)
    conn.commit()
    inserted = cur.rowcount
    cur.close()
    conn.close()
    return inserted


def analyze_costs(records):
    """分析实际交易成本"""
    buy_records = [r for r in records if r["direction"] == "BUY"]
    sell_records = [r for r in records if r["direction"] == "SELL"]

    def calc_rates(items, fee_key):
        rates = []
        for r in items:
            if r["amount"] > 0:
                rates.append(r[fee_key] / r["amount"])
        if not rates:
            return None, None
        median = statistics.median(rates)
        # 众数：取最接近中位数的那个常见值
        counter = Counter([round(x, 6) for x in rates])
        mode = counter.most_common(1)[0][0] if counter else None
        return median, mode

    # BUY 手续费
    buy_comm_median, buy_comm_mode = calc_rates(buy_records, "commission")
    # SELL 手续费
    sell_comm_median, sell_comm_mode = calc_rates(sell_records, "commission")
    # SELL 印花税
    sell_tax_median, sell_tax_mode = calc_rates(sell_records, "stamp_tax")

    # 过户费按市场分
    sh_records = [r for r in records if r["market"] == "上海A股"]
    sz_records = [r for r in records if r["market"] == "深圳A股"]

    sh_transfer_median, _ = calc_rates(sh_records, "transfer_fee")
    sz_transfer_median, _ = calc_rates(sz_records, "transfer_fee")

    def fmt(val):
        return f"{val:.6f}" if val is not None else "N/A"

    print("\n========== 实际交易成本统计 ==========")
    print(f"BUY 手续费率:  中位数={fmt(buy_comm_median)}, 众数={fmt(buy_comm_mode)}")
    print(f"SELL 手续费率: 中位数={fmt(sell_comm_median)}, 众数={fmt(sell_comm_mode)}")
    print(f"SELL 印花税率: 中位数={fmt(sell_tax_median)}, 众数={fmt(sell_tax_mode)}")
    print(f"沪市过户费率:  中位数={fmt(sh_transfer_median)}")
    print(f"深市过户费率:  中位数={fmt(sz_transfer_median)}")
    print("=====================================\n")

    return {
        "buy_commission_median": buy_comm_median,
        "buy_commission_mode": buy_comm_mode,
        "sell_commission_median": sell_comm_median,
        "sell_commission_mode": sell_comm_mode,
        "sell_stamp_tax_median": sell_tax_median,
        "sell_stamp_tax_mode": sell_tax_mode,
        "sh_transfer_median": sh_transfer_median,
        "sz_transfer_median": sz_transfer_median,
    }


def main():
    print("=" * 60)
    print("stock_trades 全量重建脚本")
    print("=" * 60)

    # 1. 解析 Excel
    print("\n[1/6] 解析 Excel 文件...")
    records1 = parse_excel(FILE1)
    records2 = parse_excel(FILE2)
    print(f"  File1: {len(records1)} 条原始记录")
    print(f"  File2: {len(records2)} 条原始记录")

    # 2. 处理记录
    print("\n[2/6] 处理记录（分类、映射）...")
    processed1, skipped1 = process_records(records1)
    processed2, skipped2 = process_records(records2)
    all_processed = processed1 + processed2
    print(f"  有效记录: {len(all_processed)} 条")
    print(f"  跳过（申购）: {skipped1['申购'] + skipped2['申购']} 条")
    print(f"  跳过（其他）: {skipped1['其他'] + skipped2['其他']} 条")

    # 3. 清除旧数据（2023-01-01 ~ 2026-04-28）
    print("\n[3/6] 清除旧数据（2023-01-01 ~ 2026-04-28）...")
    conn = psycopg.connect(**DB_CONFIG)
    cur = conn.cursor()
    cur.execute("""
        DELETE FROM public.stock_trades
        WHERE trade_date >= '2023-01-01' AND trade_date <= '2026-04-28'
    """)
    deleted = cur.rowcount
    conn.commit()
    cur.close()
    conn.close()
    print(f"  已删除 {deleted} 条旧记录")

    # 4. 批量导入
    print("\n[4/6] 批量导入新数据...")
    inserted = insert_records(all_processed)
    print(f"  已插入 {inserted} 条记录")

    # 5. 验证
    print("\n[5/6] 验证数据...")
    conn = psycopg.connect(**DB_CONFIG)
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM public.stock_trades WHERE trade_date >= '2023-01-01' AND trade_date <= '2026-04-28'")
    count_new = cur.fetchone()[0]

    cur.execute("SELECT MIN(trade_date), MAX(trade_date) FROM public.stock_trades")
    min_date, max_date = cur.fetchone()

    cur.execute("SELECT direction, COUNT(*) FROM (SELECT CASE WHEN trade_type='买入' THEN 'BUY' ELSE 'SELL' END as direction FROM public.stock_trades WHERE trade_date >= '2023-01-01' AND trade_date <= '2026-04-28') t GROUP BY direction")
    direction_counts = cur.fetchall()

    cur.execute("SELECT COUNT(*) FROM stock_trades_backup_20260429")
    backup_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM public.stock_trades")
    total_count = cur.fetchone()[0]

    cur.close()
    conn.close()

    print(f"  新导入记录数: {count_new}")
    print(f"  日期范围: {min_date} ~ {max_date}")
    print(f"  买卖分布: {direction_counts}")
    print(f"  备份表记录数: {backup_count}")
    print(f"  当前总记录数: {total_count}")

    # 6. 成本分析
    print("\n[6/6] 交易成本校准...")
    cost_stats = analyze_costs(all_processed)

    print("\n========== 任务完成 ==========")
    print(f"原始记录: {len(records1) + len(records2)} 条")
    print(f"有效记录: {len(all_processed)} 条")
    print(f"已插入: {inserted} 条")
    print(f"数据库新范围记录: {count_new} 条")
    print("==============================")


if __name__ == "__main__":
    main()
