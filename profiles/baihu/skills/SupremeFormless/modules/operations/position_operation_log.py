from __future__ import annotations


def ensure_schema(conn, commit: bool = True) -> None:
    """Create operation log tables if they do not exist.

    Required table by spec: ``public.stock_operation_log``.
    A compatibility table ``public.position_operation_log`` is also created for
    existing report queries in this workspace.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.stock_operation_log (
                id SERIAL PRIMARY KEY,
                ts_code TEXT,
                name TEXT,
                operation TEXT CHECK (operation IN ('buy', 'sell', 'adjust')),
                shares INT,
                price NUMERIC(10,2),
                operation_time TIMESTAMP,
                notes TEXT,
                created_at TIMESTAMP DEFAULT now()
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.position_operation_log (
                id SERIAL PRIMARY KEY,
                ts_code TEXT,
                name TEXT,
                operation_type TEXT,
                quantity INT,
                price NUMERIC(10,2),
                trade_date DATE,
                trade_time TIMESTAMP,
                recommendation_snapshot_id TEXT,
                notes TEXT,
                created_at TIMESTAMP DEFAULT now()
            )
            """
        )

    if commit:
        conn.commit()
