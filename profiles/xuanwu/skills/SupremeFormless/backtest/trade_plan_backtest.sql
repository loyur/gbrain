CREATE TABLE IF NOT EXISTS public.trade_plan_backtest (
    id SERIAL PRIMARY KEY,
    recommendation_snapshot_id TEXT,
    ts_code TEXT,
    plan_date DATE,
    planned_entry NUMERIC,
    stop_loss_price NUMERIC,
    take_profit_price NUMERIC,
    planned_holding_days INTEGER,
    executed_entry NUMERIC,
    executed_exit NUMERIC,
    executed_buy_time TIMESTAMP,
    executed_sell_time TIMESTAMP,
    mae NUMERIC,
    mfe NUMERIC,
    direction_correct BOOLEAN,
    stop_loss_hit BOOLEAN,
    take_profit_hit BOOLEAN,
    expired_without_hit BOOLEAN,
    result_status TEXT,
    result_note TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_trade_plan_backtest_snapshot_id
ON public.trade_plan_backtest(recommendation_snapshot_id);

CREATE INDEX IF NOT EXISTS idx_trade_plan_backtest_ts_code_plan_date
ON public.trade_plan_backtest(ts_code, plan_date DESC);

CREATE INDEX IF NOT EXISTS idx_trade_plan_backtest_created_at
ON public.trade_plan_backtest(created_at DESC);
