#!/usr/bin/env python3
"""
Dynamic stop loss / trailing profit module for QMT trading.

Stop-loss and trailing-profit percentages are loaded from
skills/SupremeFormless/config/stop_loss_config.json.

Priority:
    P1 HARD_STOP_PCT              # fixed stop
    P2 MA60 stop                  # close < MA60 -> next-day sell
    P3 BIAS5 profit take         # BIAS5 >= 10% -> reduce 50%
    P4 trailing stop              # profit >= TRAIL_ACTIVATE_PCT and pullback TRAIL_DRAWDOWN_PCT
    P5 MA20 stop                  # close < MA20 for 2 days -> next-day sell
"""
import sys
from pathlib import Path
from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Optional

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from skills.SupremeFormless.modules.operations.stop_loss_config import load_stop_loss_config

# constants
STOP_LOSS_PARAMS = load_stop_loss_config()
HARD_STOP_PCT = STOP_LOSS_PARAMS["hard_stop_pct"]
TRAIL_ACTIVATE_PCT = STOP_LOSS_PARAMS["trail_activate_pct"]
TRAIL_DRAWDOWN_PCT = STOP_LOSS_PARAMS["trail_drawdown_pct"]
BIAS5_THRESHOLD = 0.10
MA20_EARLIEST_TRIGGER = time(hour=10, minute=0)


def _round2(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _calc_ma(closes: list[float], period: int) -> Optional[float]:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def _calc_bias(close: float, ma: Optional[float]) -> Optional[float]:
    if ma is None or ma == 0:
        return None
    return (close - ma) / ma


def _normalize_time(now_value: Any) -> Optional[time]:
    if now_value is None:
        return None
    if isinstance(now_value, time):
        return now_value
    if isinstance(now_value, datetime):
        return now_value.time()
    if isinstance(now_value, str):
        text = now_value.strip()
        for fmt in ('%H:%M:%S', '%H:%M'):
            try:
                return datetime.strptime(text, fmt).time()
            except ValueError:
                continue
    return None


def get_dynamic_stop_price(peak_price: float, trail_drawdown_pct: float = TRAIL_DRAWDOWN_PCT) -> float:
    """Trailing stop price = peak * (1 - trail_drawdown_pct)."""
    stop = peak_price * (1 - trail_drawdown_pct)
    return _round2(stop)


def check_stop_profit(
    ts_code: str,
    current_price: float,
    entry_price: float,
    highest_since_entry: float,
    *,
    ma20: Optional[float] = None,
    ma60: Optional[float] = None,
    bias5: Optional[float] = None,
    bias20: Optional[float] = None,
    ma20_breach_days: int = 0,
    ma_observe_only: bool = True,
    now_time: Any = None,
    hard_stop_pct: float = HARD_STOP_PCT,
    trail_activate_pct: float = TRAIL_ACTIVATE_PCT,
    trail_drawdown_pct: float = TRAIL_DRAWDOWN_PCT,
) -> Dict[str, Any]:
    """
    Comprehensive stop-loss / trailing-profit check.

    Backward compatible with the old 4-arg call. When MA context is absent,
    only P1/P4 are evaluated.
    """
    if bias5 is None and bias20 is not None:
        bias5 = bias20

    peak_profit_pct = (highest_since_entry - entry_price) / entry_price if entry_price > 0 else 0.0
    activation = peak_profit_pct >= trail_activate_pct
    profit_pct = (current_price - entry_price) / entry_price if entry_price > 0 else 0.0

    hard_stop_price = entry_price * (1 - hard_stop_pct)
    trail_stop_price = get_dynamic_stop_price(highest_since_entry, trail_drawdown_pct) if activation else None
    normalized_now = _normalize_time(now_time)

    # P1 hard stop always wins
    if entry_price > 0 and current_price <= hard_stop_price:
        return {
            'action': 'sell',
            'type': 'hard_stop',
            'reason': f'hard stop (loss {profit_pct*100:.2f}%, line {hard_stop_price:.2f})',
            'stop_price': _round2(hard_stop_price),
            'profit_pct': profit_pct,
            'peak_profit_pct': peak_profit_pct,
            'activation': activation,
            'ma_observe_only': ma_observe_only,
            'observations': [],
        }

    observations: list[dict[str, Any]] = []

    def add_observation(rule_type: str, reason: str, stop_price: Optional[float] = None) -> None:
        observations.append({
            'type': rule_type,
            'reason': reason,
            'stop_price': stop_price,
        })

    if ma20 and ma20 > 0:
        bias5 = _calc_bias(current_price, ma20) if bias5 is None else bias5
        if bias5 is not None and bias5 >= BIAS5_THRESHOLD:
            observation_type = 'bias_profit_take_observe' if ma_observe_only else 'bias_profit_take'
            observation_reason = f'P3 bias5 {bias5:.2%} >= {BIAS5_THRESHOLD:.0%}, reduce 50%'
            observation_stop_price = _round2(ma20)
            add_observation(observation_type, observation_reason, observation_stop_price)
            if not ma_observe_only:
                return {
                    'action': 'sell',
                    'type': 'bias_profit_take',
                    'reason': observation_reason,
                    'stop_price': observation_stop_price,
                    'profit_pct': profit_pct,
                    'peak_profit_pct': peak_profit_pct,
                    'activation': activation,
                    'sell_fraction': 0.5,
                    'ma_observe_only': False,
                    'bias5': bias5,
                    'observations': observations,
                    'observation_type': observation_type,
                    'observation_reason': observation_reason,
                }

    if ma60 and ma60 > 0 and current_price < ma60:
        observation_type = 'ma60_stop_observe' if ma_observe_only else 'ma60_stop'
        observation_reason = f'P2 close {current_price:.2f} < MA60 {ma60:.2f}'
        observation_stop_price = _round2(ma60)
        add_observation(observation_type, observation_reason, observation_stop_price)
        if not ma_observe_only:
            return {
                'action': 'sell',
                'type': 'ma60_stop',
                'reason': observation_reason,
                'stop_price': observation_stop_price,
                'profit_pct': profit_pct,
                'peak_profit_pct': peak_profit_pct,
                'activation': activation,
                'ma_observe_only': False,
                'bias5': bias5,
                'observations': observations,
                'observation_type': observation_type,
                'observation_reason': observation_reason,
            }

    if ma20 and ma20 > 0 and current_price < ma20 and ma20_breach_days >= 1:
        if normalized_now is None or normalized_now >= MA20_EARLIEST_TRIGGER:
            observation_type = 'ma20_stop_observe' if ma_observe_only else 'ma20_stop'
            observation_reason = f'P5 close {current_price:.2f} < MA20 {ma20:.2f}, breach_days={ma20_breach_days}'
            observation_stop_price = _round2(ma20)
            add_observation(observation_type, observation_reason, observation_stop_price)
            if not ma_observe_only:
                return {
                    'action': 'sell',
                    'type': 'ma20_stop',
                    'reason': observation_reason,
                    'stop_price': observation_stop_price,
                    'profit_pct': profit_pct,
                    'peak_profit_pct': peak_profit_pct,
                    'activation': activation,
                    'ma_observe_only': False,
                    'bias5': bias5,
                    'observations': observations,
                    'observation_type': observation_type,
                    'observation_reason': observation_reason,
                }

    # P4 trailing stop remains actionable even when MA rules are observe-only
    if activation and trail_stop_price and current_price <= trail_stop_price:
        return {
            'action': 'sell',
            'type': 'trailing',
            'reason': f'trailing stop (peak {highest_since_entry:.2f} pullback to {current_price:.2f}, line {trail_stop_price:.2f})',
            'stop_price': trail_stop_price,
            'profit_pct': profit_pct,
            'peak_profit_pct': peak_profit_pct,
            'activation': activation,
            'ma_observe_only': ma_observe_only,
            'bias5': bias5,
            'observations': observations,
            'observation_type': observations[0]['type'] if observations else None,
            'observation_reason': observations[0]['reason'] if observations else None,
        }

    first_observation = observations[0] if observations else None
    hold_reason = (
        first_observation['reason']
        if first_observation
        else f'hold (profit {profit_pct*100:.2f}%, trailing {"active" if activation else "inactive"})'
    )
    return {
        'action': 'hold',
        'type': first_observation['type'] if first_observation else None,
        'reason': hold_reason,
        'stop_price': first_observation['stop_price'] if first_observation else trail_stop_price,
        'profit_pct': profit_pct,
        'peak_profit_pct': peak_profit_pct,
        'activation': activation,
        'ma_observe_only': ma_observe_only,
        'bias5': bias5,
        'observations': observations,
        'observation_type': first_observation['type'] if first_observation else None,
        'observation_reason': first_observation['reason'] if first_observation else None,
    }


def calc_position_size(
    account_total: float,
    entry_price: float,
    risk_per_trade_pct: float = 0.008,
    stop_pct: float = None,
) -> int:
    """
    Calculate max shares per trade based on risk budget.

    Formula: size = (account * risk_pct) / (entry * stop_pct)
    Rounded down to nearest 100 shares (A-share lot size).
    """
    if account_total <= 0:
        raise ValueError('account_total must be positive')
    if entry_price <= 0:
        raise ValueError('entry_price must be positive')
    if stop_pct is None:
        stop_pct = HARD_STOP_PCT
    if stop_pct <= 0:
        raise ValueError('stop_pct must be positive')
    if risk_per_trade_pct <= 0:
        raise ValueError('risk_per_trade_pct must be positive')
    if risk_per_trade_pct > 0.1:
        raise ValueError('risk_per_trade_pct must be <= 0.1 (10% of account)')

    budget = account_total * risk_per_trade_pct
    risk_per_share = entry_price * stop_pct
    raw = budget / risk_per_share
    risk_shares = int(raw // 100) * 100
    max_affordable_shares = int((account_total / entry_price) // 100) * 100
    return min(risk_shares, max_affordable_shares)


if __name__ == '__main__':
    print(f'HARD_STOP={HARD_STOP_PCT*100:.0f}% | TRAIL_ACTIVATE>={TRAIL_ACTIVATE_PCT*100:.0f}% | TRAIL_DRAWDOWN={TRAIL_DRAWDOWN_PCT*100:.0f}%')

    tests = [
        # (ts_code, current, entry, peak, expected_action, expected_type, desc)
        ('002594', 95.50, 101.0, 101.0, 'sell', 'hard_stop', 'BYD -5.45% hits hard stop'),
        ('002594', 96.10, 101.0, 101.0, 'hold', None, 'BYD -4.85% no trigger'),
        ('002960', 13.02, 11.84, 13.02, 'hold', None, 'QFJF +9.97% trailing active but no pullback'),
        ('002960', 12.44, 11.84, 12.44, 'hold', None, 'QFJF +5.07% trailing inactive'),
        ('001338', 14.10, 13.30, 15.00, 'sell', 'trailing', 'YS peak+12.78% pulled back to 3% line'),
        ('001338', 13.80, 13.30, 13.80, 'hold', None, 'YS peak+3.76% trailing inactive'),
        ('BOUND07', 95.0, 100.0, 100.0, 'sell', 'hard_stop', 'Exactly -5% triggers hard stop'),
        ('BOUND10', 105.0, 100.0, 105.0, 'hold', None, 'Exactly +5% keeps trailing inactive'),
        ('BOUNDTR', 112.8, 100.0, 120.0, 'sell', 'trailing', 'Exactly touching trailing line triggers sell'),
    ]

    ok = 0
    for ts_code, cur, entry, peak, exp_action, exp_type, desc in tests:
        r = check_stop_profit(ts_code, cur, entry, peak)
        ok_act = r['action'] == exp_action
        ok_type = (r.get('type') == exp_type) if exp_type else True
        status = 'OK' if (ok_act and ok_type) else 'FAIL'
        print(f'  [{status}] {desc} -> {r["action"]} {r.get("type","")} | {r["reason"]}')
        if status == 'OK':
            ok += 1

    print(f'\n{ok}/{len(tests)} tests passed')

    # position size
    size = calc_position_size(100000, 20.0)
    print(f'\nPosition size (100k, 20元, 5% stop): {size}股')

    # boundary: invalid inputs should be handled gracefully (no crash)
    invalid_inputs = [
        (100000, 0, HARD_STOP_PCT, 'entry_price=0'),
        (100000, 20.0, 0, 'stop_pct=0'),
        (-100000, 20.0, HARD_STOP_PCT, 'negative account_total'),
        (100000, -20.0, HARD_STOP_PCT, 'negative entry_price'),
        (100000, 20.0, -0.07, 'negative stop_pct'),
    ]
    for acc, price, stop, desc in invalid_inputs:
        try:
            _ = calc_position_size(acc, price, stop_pct=stop)
            print(f'  [FAIL] {desc} should raise ValueError')
        except ValueError as e:
            print(f'  [OK] {desc} handled: {e}')

    small_size = calc_position_size(1000, 20.0)
    print(f'Small capital position size (1k, 20元): {small_size}股')


# ===== 资金管理核心参数 =====
RISK_PER_TRADE_PCT = 0.008       # 单笔初始风险预算：账户总额的 0.8%
BASE_POSITION_PCT = 0.10         # 标准单票目标仓位：账户总额的 10%
MAX_POSITION_PCT = 0.20          # 单票绝对仓位上限：20%（已了结盈利后才扩仓）
MAX_HOLDINGS = 4                 # 同时持仓股票数量上限：4只
MIN_CASH_PCT = 0.20              # 最低现金保留：20%

# ===== 分批建仓 =====
ADD1_TRIGGER_PCT = 0.03          # 浮盈达到 +3% 才允许第一次加仓
ADD2_TRIGGER_PCT = 0.06          # 浮盈达到 +6% 才允许第二次加仓
ALLOW_AVERAGE_DOWN = False       # 禁止亏损加仓
MAX_ADD_TIMES = 2                # 最多加仓2次

LOT_SIZE = 100                   # A股最小交易单位


def floor_lot(shares: float) -> int:
    """向下取整到100股（A 股最小交易单位）"""
    return int(shares // LOT_SIZE) * LOT_SIZE


def calc_single_risk_budget(account_total: float) -> float:
    """单笔风险预算 = 账户总额 × 0.8%"""
    if account_total <= 0:
        raise ValueError("account_total must be positive")
    return account_total * RISK_PER_TRADE_PCT


def calc_risk_capped_position_value(account_total: float) -> float:
    """按风险预算倒推的最大持仓市值"""
    return calc_single_risk_budget(account_total) / HARD_STOP_PCT


def calc_base_target_position_value(account_total: float) -> float:
    """标准目标仓位（取风险上限和 BASE_POSITION_PCT 的较小值）"""
    return min(account_total * BASE_POSITION_PCT,
               calc_risk_capped_position_value(account_total))


def calc_base_target_shares(account_total: float, buy_price: float) -> int:
    """基于账户总额和买入价计算目标持股数（手）"""
    if buy_price <= 0:
        raise ValueError("buy_price must be positive")
    risk_cap_value = calc_risk_capped_position_value(account_total)
    cap_value = account_total * BASE_POSITION_PCT
    target_value = min(risk_cap_value, cap_value)
    # Cap by actual affordable amount
    max_affordable = account_total * 0.95  # keep 5% for fees
    target_value = min(target_value, max_affordable)
    return floor_lot(target_value / buy_price)


def calc_entry_tranches(account_total: float, buy_price: float) -> tuple[int, int, int]:
    """分批建仓股数：首仓10% / 加仓5% / 加仓5%（账户比例）"""
    # 首仓 10% 账户资金
    s1 = floor_lot((account_total * 0.10) / buy_price)
    # 加仓1: 5% 账户资金
    s2 = floor_lot((account_total * 0.05) / buy_price)
    # 加仓2: 5% 账户资金
    s3 = floor_lot((account_total * 0.05) / buy_price)
    return s1, s2, s3


def calc_max_position_shares(account_total: float, current_price: float) -> int:
    """单票最大仓位股数（上限20%）"""
    if current_price <= 0:
        raise ValueError("current_price must be positive")
    return floor_lot((account_total * MAX_POSITION_PCT) / current_price)


def is_add1_allowed(current_profit_pct: float) -> bool:
    return current_profit_pct >= ADD1_TRIGGER_PCT


def is_add2_allowed(current_profit_pct: float) -> bool:
    return current_profit_pct >= ADD2_TRIGGER_PCT


def is_winner_expansion_allowed(avg_cost: float, highest_since_entry: float) -> bool:
    """只有动态止盈激活且止损线高于成本价时才允许扩仓到20%"""
    peak_profit_pct = (highest_since_entry - avg_cost) / avg_cost
    if peak_profit_pct < TRAIL_ACTIVATE_PCT:
        return False
    return (highest_since_entry * (1 - TRAIL_DRAWDOWN_PCT)) >= avg_cost


def can_open_position(
    account_total: float,
    current_cash: float,
    new_position_value: float,
) -> bool:
    """
    检查是否可以在保留 MIN_CASH_PCT 现金储备的前提下开新仓。
    返回 True 可以开仓，False 表示会跌破现金底线。
    """
    min_cash = account_total * MIN_CASH_PCT
    return (current_cash - new_position_value) >= min_cash
