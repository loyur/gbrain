-- Add trailing-stop auto-trade control columns to sf.live_trading_pool.
-- Safe to run repeatedly (PostgreSQL).

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'sf'
          AND table_name = 'live_trading_pool'
          AND column_name = 'selling_lock'
    ) THEN
        ALTER TABLE sf.live_trading_pool
            ADD COLUMN selling_lock BOOLEAN NOT NULL DEFAULT FALSE;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'sf'
          AND table_name = 'live_trading_pool'
          AND column_name = 'manual_sell_pending'
    ) THEN
        ALTER TABLE sf.live_trading_pool
            ADD COLUMN manual_sell_pending BOOLEAN NOT NULL DEFAULT FALSE;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'sf'
          AND table_name = 'live_trading_pool'
          AND column_name = 'sell_order_id'
    ) THEN
        ALTER TABLE sf.live_trading_pool
            ADD COLUMN sell_order_id VARCHAR(50);
    END IF;
END
$$;
