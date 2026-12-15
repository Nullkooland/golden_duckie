"""Market-implied China ERP proxy: index earnings yield minus CN 10Y yield.

The configured ERP in ``Settings`` remains the baseline discount-rate input.
This module computes an observable cross-check from index trailing PE and the
China 10Y government yield; all arithmetic is kept in a single lazy Polars plan.
"""

from collections.abc import Sequence

import polars as pl

from golden_duckie.astock_data.models import IndexPePoint, TreasuryYieldPoint

_EMPTY_COLUMNS = (
    "date",
    "pe_ttm",
    "earnings_yield",
    "cn10y",
    "implied_erp",
    "spread_vs_configured",
)


def _empty_frame() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "date": pl.Date,
            "pe_ttm": pl.Float64,
            "earnings_yield": pl.Float64,
            "cn10y": pl.Float64,
            "implied_erp": pl.Float64,
            "spread_vs_configured": pl.Float64,
        }
    )


def build_implied_erp_frame(
    pe_points: Sequence[IndexPePoint],
    cn10y_points: Sequence[TreasuryYieldPoint],
    *,
    configured_erp: float,
) -> pl.DataFrame:
    """Join PE history with CN 10Y yields and compute the implied ERP proxy."""
    if not pe_points or not cn10y_points:
        return _empty_frame()
    pe_lf = (
        pl.DataFrame(
            {
                "date": [point.date for point in pe_points],
                "pe_ttm": [point.pe_ttm for point in pe_points],
            }
        )
        .lazy()
        .with_columns(
            pl.col("date").cast(pl.Date),
            pl.col("pe_ttm").cast(pl.Float64),
        )
        .unique(subset=["date"], keep="last")
        .sort("date")
    )
    cn_lf = (
        pl.DataFrame(
            {
                "date": [point.date for point in cn10y_points],
                "cn10y": [point.y10 for point in cn10y_points],
            }
        )
        .lazy()
        .with_columns(
            pl.col("date").cast(pl.Date),
            pl.col("cn10y").cast(pl.Float64),
        )
        .unique(subset=["date"], keep="last")
        .sort("date")
    )
    earnings_yield = pl.when(pl.col("pe_ttm") > 0).then(1.0 / pl.col("pe_ttm")).otherwise(None)
    implied_erp = (
        pl.when(earnings_yield.is_not_null() & pl.col("cn10y").is_not_null())
        .then(earnings_yield - pl.col("cn10y"))
        .otherwise(None)
    )
    spread = (
        pl.when(implied_erp.is_not_null())
        .then(implied_erp - pl.lit(configured_erp))
        .otherwise(None)
    )
    return (
        pe_lf.join_asof(cn_lf, on="date", strategy="backward", check_sortedness=False)
        .select(
            pl.col("date"),
            pl.col("pe_ttm").round(4),
            earnings_yield.round(6).alias("earnings_yield"),
            pl.col("cn10y").round(6),
            implied_erp.round(6).alias("implied_erp"),
            spread.round(6).alias("spread_vs_configured"),
        )
        .collect()
    )


__all__ = ["build_implied_erp_frame"]
