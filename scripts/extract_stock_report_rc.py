#!/usr/bin/env python3
"""
extract_stock_report_rc.py — 从 PostgreSQL stock_report_rc 表提取券商研报写入 wiki raw

用法:
  python3 scripts/extract_stock_report_rc.py --dry-run   # 只输出统计，不写文件
  python3 scripts/extract_stock_report_rc.py --apply      # 实际写入文件
"""

import argparse
import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

# 添加 dxwx 到 path
WORKSPACE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WORKSPACE / "skills" / "SupremeFormless"))

import psycopg
from common.settings import get_db_config

RAW_DIR = WORKSPACE / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "raw" / "个股分析"

def normalize_date(d: str) -> str:
    """统一日期格式为 YYYY-MM-DD"""
    d = d.strip()
    if len(d) == 8 and d.isdigit():
        return f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return d  # 已经是 YYYY-MM-DD 格式


def format_financial_summary(row: dict) -> str:
    """格式化财务数据摘要"""
    parts = []
    if row.get('rating'):
        parts.append(f"评级:{row['rating']}")
    if row.get('tp'):
        parts.append(f"目标价:{row['tp']}")
    if row.get('np'):
        parts.append(f"净利润:{row['np']}万")
    if row.get('eps'):
        parts.append(f"EPS:{row['eps']}")
    if row.get('pe'):
        parts.append(f"PE:{row['pe']}")
    if row.get('roe'):
        parts.append(f"ROE:{row['roe']}%")
    if row.get('quarter'):
        parts.append(f"预测季度:{row['quarter']}")
    return "，".join(parts)


def is_template_report(title: str, classify: str) -> bool:
    """判断是否为批量模板式速报（无分析价值）"""
    # 过于简短或纯模板标题
    if not title or len(title.strip()) < 5:
        return True
    # 批量速报特征
    batch_patterns = [
        r'^.*?月报$', r'^.*?周报$', r'^.*?日报$',
        r'^.*?行业速递$', r'^.*?市场速评$',
    ]
    for p in batch_patterns:
        if re.match(p, title.strip()):
            return True
    return False


def merge_quarterly_predictions(records: list[dict]) -> dict:
    """合并同一只股票同一报告同一券商的不同季度预测，返回最完整的记录"""
    # 优先选有最多财务数据的记录
    def score(r):
        fields = ['np', 'eps', 'pe', 'roe', 'tp', 'op_rt', 'ev_ebitda']
        return sum(1 for f in fields if r.get(f) is not None)
    
    records.sort(key=score, reverse=True)
    best = records[0].copy()
    
    # 如果有多季度，把季度信息合并
    quarters = set()
    for r in records:
        q = r.get('quarter', '').strip()
        if q:
            quarters.add(q)
    if len(quarters) > 1:
        best['quarter'] = '/'.join(sorted(quarters))
    
    return best


def extract_all_records():
    """从数据库提取所有记录，按 (ts_code, report_date, org_name) 去重"""
    cfg = get_db_config()
    conn = psycopg.connect(**cfg)
    cur = conn.cursor()
    
    cur.execute("""
        SELECT ts_code, name, report_date, report_title, report_type, classify,
               org_name, author_name, quarter, op_rt, op_pr, tp, np, eps, pe,
               rd, roe, ev_ebitda, rating, max_price, min_price, imp_dg
        FROM stock_report_rc
        ORDER BY ts_code, report_date DESC, org_name
    """)
    
    cols = ['ts_code', 'name', 'report_date', 'report_title', 'report_type', 'classify',
            'org_name', 'author_name', 'quarter', 'op_rt', 'op_pr', 'tp', 'np', 'eps', 'pe',
            'rd', 'roe', 'ev_ebitda', 'rating', 'max_price', 'min_price', 'imp_dg']
    
    rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    conn.close()
    
    # 按 (ts_code, report_date, org_name) 分组
    groups = defaultdict(list)
    for r in rows:
        r['report_date'] = normalize_date(r['report_date'])
        key = (r['ts_code'], r['report_date'], r['org_name'])
        groups[key].append(r)
    
    # 每组取最完整的一条
    deduped = []
    for key, group in groups.items():
        merged = merge_quarterly_predictions(group)
        deduped.append(merged)
    
    # 按 ts_code 分组
    by_stock = defaultdict(list)
    for r in deduped:
        by_stock[(r['ts_code'], r['name'])].append(r)
    
    return by_stock


def format_timeline_entry(r: dict) -> str:
    """格式化单条时间线条目"""
    title = r['report_title'] or ''
    org = r['org_name'] or ''
    author = r['author_name'] or ''
    date = r['report_date']
    
    # 构建作者后缀
    author_str = f"（{author}）" if author else ""
    
    # 构建财务摘要
    fin_summary = format_financial_summary(r)
    fin_str = f" — {fin_summary}" if fin_summary else ""
    
    return f"{date} | [研报] {org}-{title}{author_str}{fin_str}"


def read_existing_entries(filepath: Path) -> set[str]:
    """读取现有文件中的研报条目，用于去重"""
    existing = set()
    if not filepath.exists():
        return existing
    
    in_timeline = False
    for line in filepath.read_text(encoding='utf-8').splitlines():
        if line.strip() == '## 时间线':
            in_timeline = True
            continue
        if in_timeline and line.startswith('## '):
            break
        if in_timeline and '|' in line:
            # 提取关键部分用于去重：日期 + 券商 + 标题关键词
            parts = line.split('|', 1)
            if len(parts) >= 2:
                # 简单去重：整行的前80字符
                existing.add(line.strip()[:80])
    
    return existing


def get_existing_stock_files() -> dict[str, Path]:
    """获取现有文件的 ts_code -> filepath 映射"""
    mapping = {}
    for f in RAW_DIR.glob("*.md"):
        name = f.stem  # e.g. "000001.SZ-平安银行"
        ts_code = name.split('-')[0]
        mapping[ts_code] = f
    return mapping


def main():
    parser = argparse.ArgumentParser(description="从 stock_report_rc 提取券商研报写入 wiki raw")
    parser.add_argument("--dry-run", action="store_true", help="只输出统计，不写文件")
    parser.add_argument("--apply", action="store_true", help="实际写入文件")
    args = parser.parse_args()
    
    if not args.dry_run and not args.apply:
        print("请指定 --dry-run 或 --apply")
        sys.exit(1)
    
    print("正在从数据库提取 stock_report_rc 数据...")
    by_stock = extract_all_records()
    existing_files = get_existing_stock_files()
    
    total_records = sum(len(v) for v in by_stock.values())
    total_stocks = len(by_stock)
    print(f"去重后共 {total_records} 条记录，覆盖 {total_stocks} 只股票")
    
    stats = {
        'stocks_processed': 0,
        'records_written': 0,
        'records_skipped_template': 0,
        'records_skipped_duplicate': 0,
        'files_created': 0,
        'files_updated': 0,
    }
    
    for (ts_code, name), records in sorted(by_stock.items()):
        stats['stocks_processed'] += 1
        
        # 过滤模板报告
        filtered = []
        for r in records:
            if is_template_report(r.get('report_title', ''), r.get('classify', '')):
                stats['records_skipped_template'] += 1
                continue
            filtered.append(r)
        
        if not filtered:
            continue
        
        # 排序：按日期降序
        filtered.sort(key=lambda r: r['report_date'], reverse=True)
        
        # 确定文件路径
        filepath = existing_files.get(ts_code)
        if not filepath:
            # 创建新文件
            safe_name = name.replace('/', '_').replace('\\', '_')
            filepath = RAW_DIR / f"{ts_code}-{safe_name}.md"
        
        # 读取已有条目去重
        existing_entries = read_existing_entries(filepath) if filepath.exists() else set()
        
        new_entries = []
        for r in filtered:
            entry = format_timeline_entry(r)
            # 去重检查
            if entry.strip()[:80] in existing_entries:
                stats['records_skipped_duplicate'] += 1
                continue
            new_entries.append(entry)
            stats['records_written'] += 1
        
        if not new_entries:
            continue
        
        if args.apply:
            if filepath.exists():
                # 追加到现有文件的时间线部分
                content = filepath.read_text(encoding='utf-8')
                # 在 "## 时间线" 之后追加
                lines = content.split('\n')
                insert_idx = None
                for i, line in enumerate(lines):
                    if line.strip() == '## 时间线':
                        insert_idx = i + 1
                        break
                
                if insert_idx is not None:
                    # 在时间线开头插入新条目
                    new_lines = [''] + new_entries + ['']
                    lines[insert_idx:insert_idx] = new_lines
                    filepath.write_text('\n'.join(lines), encoding='utf-8')
                    stats['files_updated'] += 1
                else:
                    # 没有时间线部分，追加
                    with open(filepath, 'a', encoding='utf-8') as f:
                        f.write('\n\n## 时间线\n')
                        for entry in new_entries:
                            f.write(f'\n{entry}\n')
                    stats['files_updated'] += 1
            else:
                # 创建新文件
                safe_name = name.replace('/', '_').replace('\\', '_')
                content = f"""---
title: {name} ({ts_code})
tags: [个股分析, stock_report_rc]
created: {datetime.now().isoformat()}
source: stock_report_rc
---

# {name} ({ts_code})

## 基本信息
- 代码: {ts_code}
- 名称: {name}
- 首次收录: {datetime.now().strftime('%Y-%m-%d')}

## 时间线
"""
                for entry in new_entries:
                    content += f'\n{entry}\n'
                
                filepath.write_text(content, encoding='utf-8')
                stats['files_created'] += 1
                existing_files[ts_code] = filepath
    
    # 输出统计
    print(f"\n{'='*50}")
    print(f"执行模式: {'dry-run' if args.dry_run else 'apply'}")
    print(f"处理股票数: {stats['stocks_processed']}")
    print(f"写入条目数: {stats['records_written']}")
    print(f"跳过模板报告: {stats['records_skipped_template']}")
    print(f"跳过重复条目: {stats['records_skipped_duplicate']}")
    print(f"新建文件数: {stats['files_created']}")
    print(f"更新文件数: {stats['files_updated']}")


if __name__ == "__main__":
    main()
