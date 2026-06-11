from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

COMMIT_LOG_PATH: Path = Path(__file__).resolve().parents[3] / 'memory' / 'no_chase_commits.jsonl'


def list_commits(limit: int = 10) -> list[dict]:
    """List the most recent N no_chase commits (newest first)."""
    if not COMMIT_LOG_PATH.exists():
        return []
    lines = COMMIT_LOG_PATH.read_text(encoding='utf-8').strip().split('\n')
    lines = [l for l in lines if l.strip()]
    result: list[dict] = []
    for line in reversed(lines[-limit:]):
        try:
            result.append(json.loads(line))
        except (json.JSONDecodeError, TypeError):
            continue
    return result


def show_commit(commit_hash: str) -> dict | None:
    """Show details of a specific commit by its hash."""
    if not COMMIT_LOG_PATH.exists():
        return None
    for line in COMMIT_LOG_PATH.read_text(encoding='utf-8').strip().split('\n'):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
            if data.get('commit') == commit_hash:
                return data
        except (json.JSONDecodeError, TypeError):
            continue
    return None


def commit_stats() -> dict:
    """Calculate statistics across all no_chase commits."""
    commits = list_commits(limit=99999)
    total = len(commits)
    pass_count = 0
    fail_count = 0
    net_amount = 0.0
    holding_days_sum = 0
    holding_days_count = 0

    for c in commits:
        pnl = float(c.get('realized_pnl', 0))
        trigger = c.get('trigger', '')
        if pnl >= 0:
            pass_count += 1
        else:
            if trigger == 'no_chase':
                fail_count += 1
            else:
                pass_count += 1
        net_amount += pnl
        hd = c.get('holding_days')
        if hd is not None:
            holding_days_sum += int(hd)
            holding_days_count += 1

    return {
        'total': total,
        'pass_count': pass_count,
        'fail_count': fail_count,
        'net_amount': round(net_amount, 2),
        'avg_holding_days': round(holding_days_sum / holding_days_count, 1) if holding_days_count > 0 else 0.0,
    }


def create_commit(
    ts_code: str,
    name: str,
    bias_pct: float,
    threshold: float,
    realized_pnl: float,
    holding_days: int,
    attribution: dict | None = None,
    note: str = "",
) -> dict:
    """Create a new no_chase commit and append to the JSONL log."""
    if attribution is None:
        attribution = {'price_move': 0.5, 'news_sentiment': 0.3, 'fund_flow': 0.2}

    trade_date = datetime.now().date().isoformat()
    raw = f"{ts_code}{trade_date}{str(bias_pct)}{str(realized_pnl)}"
    commit_hash = hashlib.md5(raw.encode('utf-8')).hexdigest()[:8]
    verdict = 'PASS' if realized_pnl >= 0 else 'FAIL'

    commit_data = {
        'commit': commit_hash,
        'ts': datetime.now().isoformat(),
        'ts_code': ts_code,
        'name': name,
        'action': '清仓了结',
        'trigger': 'no_chase',
        'bias_pct': bias_pct,
        'threshold': threshold,
        'realized_pnl': realized_pnl,
        'holding_days': holding_days,
        'attribution': attribution,
        'verdict': verdict,
        'note': note,
    }

    COMMIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(COMMIT_LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(json.dumps(commit_data, ensure_ascii=False) + '\n')

    return commit_data


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='no_chase 归因 Commit 追踪')
    sub = parser.add_subparsers(dest='command')

    list_parser = sub.add_parser('list', help='列出最近 commits')
    list_parser.add_argument('--limit', type=int, default=10)

    show_parser = sub.add_parser('show', help='查看某条详情')
    show_parser.add_argument('commit_hash', help='Commit hash')

    sub.add_parser('stats', help='统计')

    args = parser.parse_args()

    if args.command == 'list':
        commits = list_commits(limit=args.limit)
        if not commits:
            print('暂无 no_chase commit 记录')
        for c in commits:
            v = c.get('verdict', '?')
            emoji = '✅' if v == 'PASS' else '❌'
            print(f"{emoji} [{c['commit']}] {c['name']}({c['ts_code']}) "
                  f"bias={c.get('bias_pct', 0):.1f}% pnl={c.get('realized_pnl', 0):,.2f} "
                  f"{c.get('verdict', '')} days={c.get('holding_days', '?')}")

    elif args.command == 'show':
        c = show_commit(args.commit_hash)
        if c:
            print(json.dumps(c, indent=2, ensure_ascii=False))
        else:
            print(f'未找到 commit: {args.commit_hash}')

    elif args.command == 'stats':
        s = commit_stats()
        print(f"总 commit 数: {s['total']}")
        print(f"PASS (盈利/正常止损): {s['pass_count']}")
        print(f"FAIL (追高亏损): {s['fail_count']}")
        print(f"净盈亏: {s['net_amount']:,.2f}")
        print(f"平均持仓天数: {s['avg_holding_days']:.1f}")

    else:
        parser.print_help()
