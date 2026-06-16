#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from typing import Any, Callable

WORKSPACE_ROOT = Path.home() / '.hermes'
SKILL_ROOT = WORKSPACE_ROOT / 'skills' / 'SupremeFormless'
for _path in (WORKSPACE_ROOT, SKILL_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))


def _check_import(module_name: str, attrs: list[str] | None = None) -> tuple[bool, str, Any | None]:
    attrs = attrs or []
    try:
        module = importlib.import_module(module_name)
        missing = [name for name in attrs if not hasattr(module, name)]
        if missing:
            return False, f"Missing attributes: {', '.join(missing)}", None
        return True, 'import ok', module
    except Exception as exc:
        return False, f'{type(exc).__name__}: {exc}', None


def _check_db_connectivity(psycopg_module: Any, db_url_getter: Callable[[], str]) -> tuple[bool, str, Any | None]:
    try:
        with psycopg_module.connect(db_url_getter()) as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT 1')
                cur.fetchone()
        return True, 'database connection ok', None
    except Exception as exc:
        return False, f'{type(exc).__name__}: {exc}', None


def _check_table_exists(psycopg_module: Any, db_url_getter: Callable[[], str], table_name: str) -> tuple[bool, str]:
    try:
        with psycopg_module.connect(db_url_getter()) as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT to_regclass(%s)', (table_name,))
                exists = (cur.fetchone() or [None])[0]
        if exists:
            return True, f'{table_name} exists'
        return False, f'{table_name} not found'
    except Exception as exc:
        return False, f'{type(exc).__name__}: {exc}'


def _check_today_strategy(psycopg_module: Any, db_url_getter: Callable[[], str]) -> tuple[bool, str]:
    try:
        sources: list[tuple[str, str]] = [
            ('public.trade_plan_backtest', 'SELECT COUNT(*) FROM public.trade_plan_backtest WHERE plan_date = CURRENT_DATE'),
            (
                'public.recommendation_snapshot',
                'SELECT COUNT(*) FROM public.recommendation_snapshot WHERE COALESCE(trade_date, created_at::date) = CURRENT_DATE',
            ),
        ]

        found: list[str] = []
        inspected: list[str] = []
        with psycopg_module.connect(db_url_getter()) as conn:
            with conn.cursor() as cur:
                for table_name, query in sources:
                    cur.execute('SELECT to_regclass(%s)', (table_name,))
                    exists = (cur.fetchone() or [None])[0]
                    if not exists:
                        inspected.append(f'{table_name}=missing')
                        continue
                    cur.execute(query)
                    count = int((cur.fetchone() or [0])[0] or 0)
                    inspected.append(f'{table_name}={count}')
                    if count > 0:
                        found.append(f'{table_name}={count}')

        if found:
            return True, '今日策略记录存在: ' + ', '.join(found)
        return False, '今日无策略记录: ' + ', '.join(inspected)
    except Exception as exc:
        return False, f'{type(exc).__name__}: {exc}'


def _print_human(checks: list[dict[str, Any]]) -> None:
    for check in checks:
        status = 'PASS' if check['passed'] else 'FAIL'
        print(f'[{status}] {check["name"]}: {check["message"]}')


def main() -> int:
    parser = argparse.ArgumentParser(description='Preflight checks for SupremeFormless report generation')
    parser.add_argument('--json', action='store_true', help='Output checks in JSON format')
    args = parser.parse_args()

    checks: list[dict[str, Any]] = []

    psycopg_mod: Any | None = None
    db_url_getter: Callable[[], str] | None = None
    normalize_ts_code: Callable[[Any], str] | None = None

    ordered_import_checks: list[tuple[str, str, list[str]]] = [
        ('Check psycopg import', 'psycopg', []),
        (
            'Check skills.SupremeFormless.core.normalization import',
            'skills.SupremeFormless.core.normalization',
            ['normalize_ts_code'],
        ),
        ('Check skills.SupremeFormless.core.settings import', 'skills.SupremeFormless.core.settings', ['get_db_url']),
        (
            'Check skills.SupremeFormless.core.portfolio_risk import',
            'skills.SupremeFormless.core.portfolio_risk',
            [],
        ),
        (
            'Check skills.SupremeFormless.modules.pnl.realized_pnl import',
            'skills.SupremeFormless.modules.pnl.realized_pnl',
            ['ensure_schema', 'fetch_pending_carry_rows', 'fetch_today_realized_rows'],
        ),
        (
            'Check skills.SupremeFormless.modules.operations.pre_trade_checks import',
            'skills.SupremeFormless.modules.operations.pre_trade_checks',
            ['build_buy_checklist'],
        ),
        (
            'Check skills.SupremeFormless.modules.operations.position_operation_log import',
            'skills.SupremeFormless.modules.operations.position_operation_log',
            [],
        ),
        ('Check skills.SupremeFormless.backtest.trade_plan_backtest import', 'skills.SupremeFormless.backtest.trade_plan_backtest', []),
    ]

    for check_name, module_name, attrs in ordered_import_checks:
        passed, message, module = _check_import(module_name, attrs)
        checks.append({'name': check_name, 'passed': passed, 'message': message})
        if not passed:
            if args.json:
                print(json.dumps({'status': 'error', 'checks': checks}, ensure_ascii=False))
            else:
                _print_human(checks)
            print(f'{check_name} failed: {message}', file=sys.stderr)
            return 1

        if module_name == 'psycopg':
            psycopg_mod = module
        if module_name == 'skills.SupremeFormless.core.settings':
            db_url_getter = getattr(module, 'get_db_url')
        if module_name == 'skills.SupremeFormless.core.normalization':
            normalize_ts_code = getattr(module, 'normalize_ts_code')

    assert psycopg_mod is not None
    assert db_url_getter is not None
    assert normalize_ts_code is not None

    passed, message, _ = _check_db_connectivity(psycopg_mod, db_url_getter)
    checks.append({'name': 'Database connectivity', 'passed': passed, 'message': message})
    if not passed:
        if args.json:
            print(json.dumps({'status': 'error', 'checks': checks}, ensure_ascii=False))
        else:
            _print_human(checks)
        print(f'Database connectivity failed: {message}', file=sys.stderr)
        return 1

    table_checks = [
        ('Schema check: public.portfolio_holding', 'public.portfolio_holding'),
        ('Schema check: public.portfolio_cash_balance', 'public.portfolio_cash_balance'),
        ('Schema check: public.portfolio_capital_events', 'public.portfolio_capital_events'),
        ('Schema check: public.stock_trades', 'public.stock_trades'),
        ('Schema check: public.stock_operation_log', 'public.stock_operation_log'),
    ]

    for check_name, table_name in table_checks:
        table_passed, table_message = _check_table_exists(psycopg_mod, db_url_getter, table_name)
        checks.append({'name': check_name, 'passed': table_passed, 'message': table_message})
        if not table_passed:
            if args.json:
                print(json.dumps({'status': 'error', 'checks': checks}, ensure_ascii=False))
            else:
                _print_human(checks)
            print(f'{check_name} failed: {table_message}', file=sys.stderr)
            return 1

    strategy_passed, strategy_message = _check_today_strategy(psycopg_mod, db_url_getter)
    checks.append({'name': '[CHECK] 交易策略存在', 'passed': strategy_passed, 'message': strategy_message})

    has_failures = any(not check['passed'] for check in checks)

    if args.json:
        print(json.dumps({'status': 'error' if has_failures else 'ok', 'checks': checks}, ensure_ascii=False))
    else:
        _print_human(checks)

    return 1 if has_failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
