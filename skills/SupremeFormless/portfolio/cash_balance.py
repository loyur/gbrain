from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Mapping


FUND_CASH = "FUND_CASH"
MARGIN_USED = "MARGIN_USED"

VALID_FUND_SOURCES = {"auto", "self", "margin"}
FUND_SOURCE_ALIASES = {
    "cash": "self",
    "own": "self",
    "自有": "self",
    "自有资金": "self",
    "普通": "self",
    "普通买入": "self",
    "担保品": "self",
    "担保品买入": "self",
    "financing": "margin",
    "margin_buy": "margin",
    "margin": "margin",
    "融资": "margin",
    "融资买入": "margin",
    "两融": "margin",
    "自动": "auto",
}


@dataclass(frozen=True)
class CashBalanceBreakdown:
    """Normalized cash view for margin accounts.

    ``raw_fund_cash`` may be negative in legacy data.  A negative FUND_CASH is
    interpreted as financed amount when no dedicated MARGIN_USED row exists.
    """

    own_cash: Decimal
    margin_debt: Decimal
    net_assets: Decimal
    total_assets: Decimal
    raw_fund_cash: Decimal
    raw_margin_debt: Decimal

    @property
    def net_cash(self) -> Decimal:
        return self.net_assets

    @property
    def margin_used(self) -> Decimal:
        return self.margin_debt

    @property
    def legacy_negative_cash(self) -> bool:
        return self.raw_fund_cash < 0

    def as_float_dict(self) -> dict[str, float | bool]:
        return {
            "own_cash": float(self.own_cash),
            "margin_debt": float(self.margin_debt),
            "margin_used": float(self.margin_debt),
            "total_assets": float(self.total_assets),
            "net_assets": float(self.net_assets),
            "net_cash": float(self.net_cash),
            "raw_fund_cash": float(self.raw_fund_cash),
            "raw_margin_debt": float(self.raw_margin_debt),
            "raw_margin_used": float(self.raw_margin_debt),
            "legacy_negative_cash": self.legacy_negative_cash,
        }


def _money(value: Decimal | float | int | str | None) -> Decimal:
    if value is None:
        return Decimal("0.00")
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def normalize_fund_source(fund_source: str | None) -> str:
    source = str(fund_source or "auto").strip().lower()
    source = FUND_SOURCE_ALIASES.get(source, source)
    if source not in VALID_FUND_SOURCES:
        valid = ", ".join(sorted(VALID_FUND_SOURCES))
        raise ValueError(f"unsupported fund_source={fund_source!r}; expected one of: {valid}")
    return source


def normalize_cash_rows(rows: Mapping[str, Decimal | float | int | str | None]) -> CashBalanceBreakdown:
    fund_cash = _money(rows.get(FUND_CASH))
    margin_row = max(_money(rows.get("margin_debt", rows.get(MARGIN_USED))), Decimal("0.00"))
    legacy_margin = abs(fund_cash) if fund_cash < 0 else Decimal("0.00")
    margin_debt = max(margin_row, legacy_margin)
    # own_cash here means available cash (cash_amount), not total equity
    own_cash = max(fund_cash, Decimal("0.00"))
    total_assets = _money(rows.get("total_assets"))
    # net_assets: prefer total_assets - margin_debt; fallback own_cash - margin_debt
    if rows.get("total_assets") is not None and _money(rows.get("total_assets")) > 0:
        net_assets = total_assets - margin_debt
    elif rows.get("net_assets") is not None:
        net_assets = _money(rows.get("net_assets"))
    else:
        net_assets = own_cash - margin_debt
    return CashBalanceBreakdown(
        own_cash=own_cash,
        margin_debt=margin_debt,
        net_assets=net_assets,
        total_assets=total_assets,
        raw_fund_cash=fund_cash,
        raw_margin_debt=margin_row,
    )


def ensure_cash_balance_schema(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            ALTER TABLE public.portfolio_cash_balance
                ADD COLUMN IF NOT EXISTS margin_debt NUMERIC(20,2) DEFAULT 0,
                ADD COLUMN IF NOT EXISTS net_assets NUMERIC(20,2) DEFAULT 0,
                ADD COLUMN IF NOT EXISTS total_assets NUMERIC(20,2) DEFAULT 0
            """
        )


def read_cash_breakdown(conn, *, for_update: bool = False, ensure_rows: bool = False) -> CashBalanceBreakdown:
    ensure_cash_balance_schema(conn)
    if ensure_rows:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.portfolio_cash_balance
                    (ts_code, cash_amount, margin_debt, net_assets, total_assets, update_time)
                VALUES (%s, 0, 0, 0, 0, now())
                ON CONFLICT (ts_code) DO NOTHING
                """,
                (FUND_CASH,),
            )

    lock_clause = " FOR UPDATE" if for_update else ""
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT ts_code, cash_amount, margin_debt, net_assets, total_assets
            FROM public.portfolio_cash_balance
            WHERE ts_code IN (%s, %s)
            {lock_clause}
            """,
            (FUND_CASH, MARGIN_USED),
        )
        rows = {}
        for row in cur.fetchall():
            if row[0] == FUND_CASH:
                rows[FUND_CASH] = row[1]
                rows["margin_debt"] = row[2]
                rows["net_assets"] = row[3]
                rows["total_assets"] = row[4]
            elif row[0] == MARGIN_USED:
                rows[MARGIN_USED] = row[1]
    return normalize_cash_rows(rows)


def write_cash_breakdown(
    conn,
    own_cash: Decimal | float,
    margin_used: Decimal | float,
    net_assets: Decimal | float | None = None,
    total_assets: Decimal | float | None = None,
) -> CashBalanceBreakdown:
    next_own_cash = max(_money(own_cash), Decimal("0.00"))
    next_margin_debt = max(_money(margin_used), Decimal("0.00"))
    next_total_assets = _money(total_assets)
    # net_assets: prefer total_assets - margin_debt; fallback param or own_cash - margin_debt
    if total_assets is not None and _money(total_assets) > 0:
        next_net_assets = next_total_assets - next_margin_debt
    elif net_assets is not None:
        next_net_assets = _money(net_assets)
    else:
        next_net_assets = next_own_cash - next_margin_debt
    ensure_cash_balance_schema(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.portfolio_cash_balance
                (ts_code, cash_amount, margin_debt, net_assets, total_assets, update_time)
            VALUES (%s, %s, %s, %s, %s, now())
            ON CONFLICT (ts_code) DO UPDATE
            SET cash_amount = EXCLUDED.cash_amount,
                margin_debt = EXCLUDED.margin_debt,
                net_assets = EXCLUDED.net_assets,
                total_assets = EXCLUDED.total_assets,
                update_time = now()
            """,
            (FUND_CASH, next_own_cash, next_margin_debt, next_net_assets, next_total_assets),
        )
        cur.execute(
            """
            DELETE FROM public.portfolio_cash_balance
            WHERE ts_code = %s
            """,
            (MARGIN_USED,),
        )
    return normalize_cash_rows(
        {FUND_CASH: next_own_cash, "margin_debt": next_margin_debt, "net_assets": next_net_assets, "total_assets": next_total_assets}
    )
