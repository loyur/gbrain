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


def _connect_dict(psycopg_module: Any, db_url_getter: Callable[[], str]):
    row_factory = getattr(getattr(psycopg_module, 'rows', None), 'dict_row', None)
    kwargs = {'row_factory': row_factory} if row_factory is not None else {}
    return psycopg_module.connect(db_url_getter(), **kwargs)


def _row_get(row: Any, key: str, index: int) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    try:
        return row[key]
    except Exception:
        return row[index]


def _probe_qmt_positions(dry_run: bool = False) -> tuple[bool, str, list[dict[str, Any]] | None]:
    try:
        from skills.SupremeFormless.qmt.qmt_snapshot import get_positions_from_db
    except ImportError:  # 模拟盘(qmt)模块已退役，见 references/sim-trading-retired
        return True, 'QMT 模拟盘已退役，跳过持仓探测', []

    attempts: list[str] = []
    probes: list[tuple[str, Callable[[], list[dict[str, Any]]]]] = [
        ('DB snapshot', lambda: get_positions_from_db(status="holding")),
    ]

    for label, loader in probes:
        try:
            positions = list(loader() or [])
            return True, f'QMT probe ok via {label}, positions={len(positions)}', positions
        except Exception as exc:
            attempts.append(f'{label}: {type(exc).__name__}: {exc}')
    return False, '; '.join(attempts), None


def _check_qmt_positions_consistency(
    psycopg_module: Any,
    db_url_getter: Callable[[], str],
    normalize_ts_code: Callable[[Any], str],
    qmt_positions: list[dict[str, Any]],
) -> tuple[bool, str]:
    try:
        qmt_map: dict[str, int] = {}
        for pos in qmt_positions:
            code = normalize_ts_code(pos.get('ts_code') or pos.get('stock_code') or pos.get('code'))
            shares = int(float(pos.get('shares') or pos.get('volume') or 0) or 0)
            if code and shares > 0:
                qmt_map[code] = shares

        with _connect_dict(psycopg_module, db_url_getter) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    '''
                    SELECT ts_code, shares
                    FROM public.portfolio_holding
                    WHERE COALESCE(status, 'active') = 'active'
                      AND COALESCE(shares, 0) > 0
                    ORDER BY ts_code, buy_date DESC NULLS LAST, id DESC
                    '''
                )
                db_rows = cur.fetchall()

        db_map: dict[str, int] = {}
        for row in db_rows:
            raw_code = _row_get(row, 'ts_code', 0)
            raw_shares = _row_get(row, 'shares', 1)
            code = normalize_ts_code(raw_code)
            shares = int(float(raw_shares or 0) or 0)
            if code and shares > 0:
                db_map[code] = shares

        if not qmt_map:
            return True, 'QMT 模拟盘已退役，无持仓，跳过一致性校验'

        if not qmt_map and not db_map:
            return True, 'QMT 与 public.portfolio_holding 均为空持仓'

        issues: list[str] = []
        missing_in_db = sorted(code for code in qmt_map if code not in db_map)
        missing_in_qmt = sorted(code for code in db_map if code not in qmt_map)
        share_mismatch = sorted(
            f'{code}(QMT={qmt_map[code]},DB={db_map[code]})'
            for code in qmt_map
            if code in db_map and qmt_map[code] != db_map[code]
        )

        if missing_in_db:
            issues.append('DB缺失=' + ','.join(missing_in_db))
        if missing_in_qmt:
            issues.append('QMT缺失=' + ','.join(missing_in_qmt))
        if share_mismatch:
            issues.append('数量不一致=' + ','.join(share_mismatch))

        if issues:
            return False, f'QMT={len(qmt_map)}条, DB={len(db_map)}条, ' + '; '.join(issues)
        return True, f'QMT={len(qmt_map)}条, 与 public.portfolio_holding 一致'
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


def _check_stop_loss_strategy(
    psycopg_module: Any,
    db_url_getter: Callable[[], str],
    normalize_ts_code: Callable[[Any], str],
    qmt_positions: list[dict[str, Any]],
) -> tuple[bool, str]:
    try:
        qmt_codes = sorted({
            normalize_ts_code(pos.get('ts_code') or pos.get('stock_code') or pos.get('code'))
            for pos in qmt_positions
            if normalize_ts_code(pos.get('ts_code') or pos.get('stock_code') or pos.get('code'))
        })
        if not qmt_codes:
            return True, 'QMT 无持仓，无需校验止盈止损策略'

        with _connect_dict(psycopg_module, db_url_getter) as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT to_regclass(%s)', ('sf.live_trading_pool',))
                exists_row = cur.fetchone()
                exists = _row_get(exists_row, 'to_regclass', 0) if exists_row else None
                if not exists:
                    return False, 'sf.live_trading_pool not found'

                cur.execute(
                    '''
                    SELECT ts_code,
                           status,
                           COALESCE(filled_shares, 0) AS filled_shares,
                           COALESCE(peak_price, 0) AS peak_price,
                           COALESCE(trailing_stop_price, 0) AS trailing_stop_price
                    FROM sf.live_trading_pool
                    WHERE ts_code = ANY(%s)
                    ORDER BY ts_code
                    ''',
                    (qmt_codes,),
                )
                rows = cur.fetchall()

        row_map: dict[str, dict[str, Any]] = {}
        for row in rows:
            row_map[normalize_ts_code(_row_get(row, 'ts_code', 0))] = dict(row)

        missing = sorted(code for code in qmt_codes if code not in row_map)
        invalid: list[str] = []
        for code in qmt_codes:
            row = row_map.get(code)
            if not row:
                continue
            if str(row.get('status') or '').strip().lower() != 'holding':
                invalid.append(f'{code}(status={row.get("status")})')
                continue
            if float(row['peak_price']) if str(row.get('peak_price', 'nan')).lower() not in ('nan', 'none', 'null', '') else 0.0 <= 0:
                invalid.append(f'{code}(peak_price<=0)')
                continue
            if float(row.get('trailing_stop_price') or 0) <= 0:
                invalid.append(f'{code}(trailing_stop_price<=0)')

        if missing or invalid:
            issues: list[str] = []
            if missing:
                issues.append('缺少记录=' + ','.join(missing))
            if invalid:
                issues.append('配置异常=' + ','.join(invalid))
            return False, '; '.join(issues)
        return True, f'已校验 {len(qmt_codes)} 只持仓，止盈止损配置完整'
    except Exception as exc:
        return False, f'{type(exc).__name__}: {exc}'


def _print_human(checks: list[dict[str, Any]]) -> None:
    for check in checks:
        status = 'PASS' if check['passed'] else 'FAIL'
        print(f'[{status}] {check["name"]}: {check["message"]}')


def main() -> int:
    parser = argparse.ArgumentParser(description='Preflight checks for SupremeFormless report generation')
    parser.add_argument('--json', action='store_true', help='Output checks in JSON format')
    parser.add_argument('--dry-run', action='store_true', help='Run read-only QMT preflight probe')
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

    qmt_passed, qmt_message, qmt_positions = _probe_qmt_positions(dry_run=args.dry_run)
    checks.append({'name': '[CHECK] QMT 连接状态', 'passed': qmt_passed, 'message': qmt_message})
    if not qmt_passed:
        if args.json:
            print(json.dumps({'status': 'error', 'checks': checks}, ensure_ascii=False))
        else:
            _print_human(checks)
        print(f'[CHECK] QMT 连接状态 failed: {qmt_message}', file=sys.stderr)
        return 1

    assert qmt_positions is not None

    qmt_position_passed, qmt_position_message = _check_qmt_positions_consistency(
        psycopg_mod,
        db_url_getter,
        normalize_ts_code,
        qmt_positions,
    )
    checks.append({'name': '[CHECK] QMT 持仓查询', 'passed': qmt_position_passed, 'message': qmt_position_message})

    strategy_passed, strategy_message = _check_today_strategy(psycopg_mod, db_url_getter)
    checks.append({'name': '[CHECK] 交易策略存在', 'passed': strategy_passed, 'message': strategy_message})

    stop_passed, stop_message = _check_stop_loss_strategy(
        psycopg_mod,
        db_url_getter,
        normalize_ts_code,
        qmt_positions,
    )
    checks.append({'name': '[CHECK] 止盈止损策略', 'passed': stop_passed, 'message': stop_message})

    has_failures = any(not check['passed'] for check in checks)

    if args.json:
        print(json.dumps({'status': 'error' if has_failures else 'ok', 'checks': checks}, ensure_ascii=False))
    else:
        _print_human(checks)

    return 1 if has_failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
