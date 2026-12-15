"""Point-in-time ROIC / WACC factor backtest helpers over Polars frames.

The module is pure: callers load local price Parquet files and fetched
financial statements, then call these functions. All arithmetic uses Polars
expressions; polars_talib supplies the rolling beta point estimates.
"""

from dataclasses import dataclass
from datetime import date as Date

import polars as pl
import polars_talib as ta

from golden_duckie.core.parse import parse_float

_TTM_FIELDS: tuple[str, ...] = (
    "operating_profit",
    "finance_expense",
    "investment_income",
    "fair_value_change_income",
    "other_income",
    "asset_disposal_income",
    "income_tax",
    "total_profit",
    "interest_expense",
)
_CORE_ADJUSTMENTS: tuple[str, ...] = (
    "investment_income",
    "fair_value_change_income",
    "other_income",
    "asset_disposal_income",
)
_STATUTORY_TAX_RATE = 0.25


def build_quarterly_fundamentals(
    income: pl.DataFrame,
    balance: pl.DataFrame,
    *,
    secid: str,
) -> pl.DataFrame:
    """Build quarterly TTM ROIC and debt inputs for one stock."""
    metric_exprs = [pl.col(name).cast(pl.Float64) for name in _TTM_FIELDS]
    base = (
        income.lazy()
        .sort(["year", "quarter"])
        .unique(subset=["year", "quarter"], keep="last")
        .with_columns(metric_exprs)
        .select("year", "quarter", "notice_date", "report_date", *_TTM_FIELDS)
    )
    prior_same = base.select(
        (pl.col("year") + 1).alias("year"),
        "quarter",
        *[pl.col(name).alias(f"{name}_same") for name in _TTM_FIELDS],
    )
    prior_fy = base.filter(pl.col("quarter") == 4).select(
        (pl.col("year") + 1).alias("year"),
        *[pl.col(name).alias(f"{name}_fy") for name in _TTM_FIELDS],
    )
    joined = base.join(prior_same, on=["year", "quarter"], how="left").join(
        prior_fy, on="year", how="left"
    )
    ttm_exprs = []
    for name in _TTM_FIELDS:
        expr = (
            pl.when(pl.col("quarter") == 4)
            .then(pl.col(name))
            .otherwise(pl.col(name) + pl.col(f"{name}_fy") - pl.col(f"{name}_same"))
        )
        ttm_exprs.append(expr.alias(f"ttm_{name}"))
    income_ttm = joined.with_columns(ttm_exprs).with_columns(
        (pl.col("ttm_operating_profit") + pl.col("ttm_finance_expense")).alias("ebit_gross")
    )
    ebit_expr = pl.col("ebit_gross")
    for name in _CORE_ADJUSTMENTS:
        ebit_expr = ebit_expr - pl.col(f"ttm_{name}").fill_null(0.0)
    rate_raw = pl.col("ttm_income_tax") / pl.col("ttm_total_profit")
    rate_expr = (
        pl.when(
            (pl.col("ttm_total_profit") > 0)
            & (pl.col("ttm_total_profit").is_not_null())
            & rate_raw.is_between(0.0, 0.30)
        )
        .then(rate_raw)
        .otherwise(_STATUTORY_TAX_RATE)
    )
    income_ttm = income_ttm.with_columns(
        ebit_expr.alias("ebit_ttm"),
        rate_expr.alias("tax_rate"),
    ).with_columns((pl.col("ebit_ttm") * (1.0 - pl.col("tax_rate"))).alias("nopat_ttm"))

    bal = (
        balance.lazy()
        .sort(["year", "quarter"])
        .unique(subset=["year", "quarter"], keep="last")
        .with_columns(
            pl.col("total_equity").cast(pl.Float64),
            pl.col("interest_bearing_debt").cast(pl.Float64),
            pl.col("cash").cast(pl.Float64),
        )
    )
    bal = bal.with_columns(
        (pl.col("total_equity") + pl.col("interest_bearing_debt") - pl.col("cash")).alias("ic_end")
    )
    bal_prior_same = bal.select(
        (pl.col("year") + 1).alias("year"),
        "quarter",
        pl.col("ic_end").alias("ic_same"),
        pl.col("interest_bearing_debt").alias("debt_same"),
    )
    bal_prior_fy = bal.filter(pl.col("quarter") == 4).select(
        (pl.col("year") + 1).alias("year"),
        pl.col("ic_end").alias("ic_fy"),
        pl.col("interest_bearing_debt").alias("debt_fy"),
    )
    bal = (
        bal.join(bal_prior_same, on=["year", "quarter"], how="left")
        .join(bal_prior_fy, on="year", how="left")
        .with_columns(
            pl.coalesce(
                pl.col("ic_same"),
                pl.when(pl.col("quarter") != 4).then(pl.col("ic_fy")).otherwise(None),
            ).alias("ic_prior"),
            pl.coalesce(
                pl.col("debt_same"),
                pl.when(pl.col("quarter") != 4).then(pl.col("debt_fy")).otherwise(None),
            ).alias("debt_prior"),
        )
        .with_columns(
            pl.when(pl.col("ic_prior").is_not_null() & pl.col("ic_end").is_not_null())
            .then((pl.col("ic_end") + pl.col("ic_prior")) / 2.0)
            .otherwise(pl.col("ic_end"))
            .alias("ic_avg"),
            pl.when(
                pl.col("debt_prior").is_not_null() & pl.col("interest_bearing_debt").is_not_null()
            )
            .then((pl.col("interest_bearing_debt") + pl.col("debt_prior")) / 2.0)
            .otherwise(pl.col("interest_bearing_debt"))
            .alias("avg_debt"),
        )
        .select(
            "year",
            "quarter",
            pl.col("notice_date").alias("balance_notice_date"),
            "total_equity",
            "interest_bearing_debt",
            "cash",
            "ic_end",
            "ic_prior",
            "ic_avg",
            "avg_debt",
        )
    )
    result = (
        income_ttm.join(bal, on=["year", "quarter"], how="left")
        .with_columns(
            pl.max_horizontal("notice_date", "balance_notice_date").alias("effective_notice_date"),
            pl.when((pl.col("ic_avg") > 0) & pl.col("ebit_ttm").is_not_null())
            .then(pl.col("nopat_ttm") / pl.col("ic_avg") * 100.0)
            .otherwise(None)
            .alias("roic"),
        )
        .with_columns(pl.lit(secid).alias("secid"))
        .sort(["year", "quarter"])
        .with_columns((pl.col("year") * 4 + pl.col("quarter")).alias("period_index"))
    )
    prior_same = result.select(
        (pl.col("period_index") + 4).alias("period_index"),
        pl.col("nopat_ttm").alias("prior_nopat_ttm"),
        pl.col("roic").alias("prior_roic"),
    )
    result = result.join(prior_same, on="period_index", how="left").with_columns(
        pl.when(pl.col("prior_nopat_ttm") > 0)
        .then((pl.col("nopat_ttm") / pl.col("prior_nopat_ttm") - 1.0) * 100.0)
        .otherwise(None)
        .alias("nopat_yoy"),
        pl.when(pl.col("prior_roic").is_not_null() & pl.col("roic").is_not_null())
        .then(pl.col("roic") - pl.col("prior_roic"))
        .otherwise(None)
        .alias("roic_yoy"),
    )
    return result.select(
        "secid",
        "year",
        "quarter",
        pl.col("report_date").alias("report_date"),
        pl.col("effective_notice_date").alias("notice_date"),
        "ebit_ttm",
        "tax_rate",
        "nopat_ttm",
        "ic_end",
        "ic_avg",
        "total_equity",
        "interest_bearing_debt",
        "cash",
        "avg_debt",
        "ttm_interest_expense",
        "roic",
        "nopat_yoy",
        "roic_yoy",
    ).collect()


def build_beta_series(
    stock_daily: pl.DataFrame,
    benchmark_daily: pl.DataFrame,
    *,
    window: int = 252,
) -> pl.DataFrame:
    """Return rolling raw and Blume-adjusted beta by date (Polars/TA-Lib)."""
    stock = (
        stock_daily.lazy()
        .select(pl.col("date").cast(pl.Date), pl.col("close").cast(pl.Float64))
        .filter(pl.col("close").is_not_null() & (pl.col("close") > 0))
        .sort("date")
    )
    bench = (
        benchmark_daily.lazy()
        .select(pl.col("date").cast(pl.Date), pl.col("close").cast(pl.Float64))
        .filter(pl.col("close").is_not_null() & (pl.col("close") > 0))
        .sort("date")
    )
    aligned = (
        stock.select(pl.col("date"), pl.col("close").alias("stock"))
        .join(
            bench.select(pl.col("date"), pl.col("close").alias("bench")),
            on="date",
            how="inner",
        )
        .sort("date")
    )
    result = (
        aligned.select(
            pl.col("date"),
            ta.beta(pl.col("bench"), pl.col("stock"), timeperiod=window).alias("raw_beta"),
        )
        .with_columns(
            pl.when(pl.col("raw_beta").is_finite())
            .then(pl.col("raw_beta") * 0.67 + 0.33)
            .otherwise(None)
            .alias("adjusted_beta")
        )
        .collect()
    )
    if result.height < window + 1:
        return pl.DataFrame(
            schema={
                "date": pl.Date,
                "raw_beta": pl.Float64,
                "adjusted_beta": pl.Float64,
            }
        )
    return result


@dataclass(frozen=True)
class _IndustryBetaPrior:
    median_beta: float | None
    mean_beta: float | None
    sample_count: int
    secids: tuple[str, ...]


def compute_industry_beta_prior(
    stock_daily: pl.DataFrame,
    benchmark_daily: pl.DataFrame,
    *,
    window: int = 252,
) -> _IndustryBetaPrior:
    """Compute a peer-basket Blume-adjusted beta prior from long price data."""
    required = {"secid", "date", "close"}
    missing = required - set(stock_daily.columns)
    if missing:
        raise ValueError(f"stock_daily missing columns: {sorted(missing)}")
    stock = (
        stock_daily.lazy()
        .select(
            pl.col("secid").cast(pl.Utf8),
            pl.col("date").cast(pl.Date),
            pl.col("close").cast(pl.Float64),
        )
        .filter(
            pl.col("secid").is_not_null() & pl.col("close").is_not_null() & (pl.col("close") > 0)
        )
        .sort(["secid", "date"])
    )
    bench = (
        benchmark_daily.lazy()
        .select(
            pl.col("date").cast(pl.Date),
            pl.col("close").cast(pl.Float64).alias("bench"),
        )
        .filter(pl.col("bench").is_not_null() & (pl.col("bench") > 0))
        .sort("date")
    )
    latest = (
        stock.join(bench, on="date", how="inner")
        .sort(["secid", "date"])
        .select(
            "secid",
            "date",
            ta.beta(pl.col("bench"), pl.col("close"), timeperiod=window)
            .over("secid")
            .alias("raw_beta"),
        )
        .with_columns(
            pl.when(pl.col("raw_beta").is_finite())
            .then(pl.col("raw_beta") * 0.67 + 0.33)
            .otherwise(None)
            .alias("adjusted_beta")
        )
        .filter(pl.col("adjusted_beta").is_not_null() & pl.col("adjusted_beta").is_finite())
        .sort(["secid", "date"])
        .group_by("secid")
        .agg(pl.col("adjusted_beta").last().alias("adjusted_beta"))
        .sort("secid")
        .collect()
    )
    if latest.is_empty():
        return _IndustryBetaPrior(None, None, 0, ())
    agg = latest.select(
        pl.col("adjusted_beta").median().alias("median"),
        pl.col("adjusted_beta").mean().alias("mean"),
        pl.len().alias("count"),
    ).row(0, named=True)
    return _IndustryBetaPrior(
        median_beta=agg["median"],
        mean_beta=agg["mean"],
        sample_count=int(agg["count"]),
        secids=tuple(str(v) for v in latest["secid"].to_list()),
    )


def neutralize_factor_exposure(
    panel: pl.DataFrame,
    *,
    factor_col: str,
    industry_col: str | None = None,
    market_cap_col: str | None = None,
) -> pl.DataFrame:
    """Cross-sectionally neutralize a factor by industry median and log-size."""
    required = {"date", "secid", factor_col}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(f"panel missing columns: {sorted(missing)}")
    if industry_col is not None and industry_col not in panel.columns:
        raise ValueError(f"panel missing industry column: {industry_col}")
    if market_cap_col is not None and market_cap_col not in panel.columns:
        raise ValueError(f"panel missing market-cap column: {market_cap_col}")
    frame = panel.lazy().with_columns(pl.col(factor_col).cast(pl.Float64).alias("_raw_factor"))
    if industry_col is not None:
        frame = frame.with_columns(
            (
                pl.col("_raw_factor") - pl.col("_raw_factor").median().over(["date", industry_col])
            ).alias("_industry_neutral")
        )
    else:
        frame = frame.with_columns(pl.col("_raw_factor").alias("_industry_neutral"))
    helper_columns = ["_raw_factor", "_industry_neutral", "_neutral"]
    if market_cap_col is not None:
        frame = frame.with_columns(
            pl.col(market_cap_col).cast(pl.Float64).alias("_market_cap")
        ).filter(pl.col("_market_cap") > 0)
        frame = frame.with_columns(pl.col("_market_cap").log().alias("_log_mc")).with_columns(
            (pl.col("_industry_neutral") - pl.col("_industry_neutral").mean().over("date")).alias(
                "_dy"
            ),
            (pl.col("_log_mc") - pl.col("_log_mc").mean().over("date")).alias("_dx"),
        )
        beta = (
            frame.group_by("date")
            .agg(
                (pl.col("_dx") * pl.col("_dy")).sum().alias("_sxy"),
                pl.col("_dx").pow(2).sum().alias("_sxx"),
            )
            .with_columns(
                pl.when(pl.col("_sxx") > 0)
                .then(pl.col("_sxy") / pl.col("_sxx"))
                .otherwise(0.0)
                .alias("_beta")
            )
            .select("date", "_beta")
        )
        frame = frame.join(beta, on="date", how="left").with_columns(
            (pl.col("_dy") - pl.col("_beta") * pl.col("_dx")).alias("_neutral")
        )
        helper_columns.extend(["_market_cap", "_log_mc", "_dy", "_dx", "_beta"])
    else:
        frame = frame.with_columns(pl.col("_industry_neutral").alias("_neutral"))
    result = frame.with_columns(pl.col("_neutral").alias(f"{factor_col}_neutral")).collect()
    return result.drop(helper_columns)


def reconstruct_forward_adjusted_close(
    raw_daily: pl.DataFrame,
    corporate_actions: pl.DataFrame,
) -> pl.DataFrame:
    """Rebuild forward-adjusted close from raw close and cash/bonus/transfer actions."""
    required_raw = {"date", "close"}
    if required_raw - set(raw_daily.columns):
        raise ValueError(
            f"raw_daily missing columns: {sorted(required_raw - set(raw_daily.columns))}"
        )
    required_actions = {"ex_date", "cash", "bonus", "transfer"}
    if required_actions - set(corporate_actions.columns):
        raise ValueError(
            "corporate_actions missing columns: "
            f"{sorted(required_actions - set(corporate_actions.columns))}"
        )
    raw = (
        raw_daily.lazy()
        .select(pl.col("date").cast(pl.Date), pl.col("close").cast(pl.Float64))
        .sort("date")
    )
    actions = (
        corporate_actions.lazy()
        .filter(pl.col("ex_date").is_not_null())
        .with_columns(
            pl.col("ex_date").cast(pl.Date),
            pl.col("cash").cast(pl.Float64).fill_null(0.0),
            pl.col("bonus").cast(pl.Float64).fill_null(0.0),
            pl.col("transfer").cast(pl.Float64).fill_null(0.0),
        )
        .group_by("ex_date")
        .agg(
            pl.col("cash").sum().alias("cash"),
            (1.0 + pl.col("bonus") + pl.col("transfer")).product().alias("denom"),
        )
        .sort("ex_date")
    )
    events = (
        actions.with_columns(pl.col("denom").reverse().cum_prod().reverse().alias("suffix_prod"))
        .with_columns((pl.col("cash") / pl.col("suffix_prod")).alias("term"))
        .with_columns(pl.col("term").reverse().cum_sum().reverse().alias("suffix_term"))
    )
    return (
        raw.join_asof(
            events.select("ex_date", "suffix_prod", "suffix_term"),
            left_on="date",
            right_on="ex_date",
            strategy="forward",
            allow_exact_matches=False,
            check_sortedness=False,
        )
        .with_columns(
            pl.col("suffix_prod").fill_null(1.0),
            pl.col("suffix_term").fill_null(0.0),
        )
        .with_columns(
            (pl.col("close") / pl.col("suffix_prod") - pl.col("suffix_term")).alias(
                "adjusted_close"
            )
        )
        .select(
            "date",
            pl.col("close").alias("raw_close"),
            "adjusted_close",
        )
        .collect()
    )


def build_domain_growth_score(panel: pl.DataFrame) -> pl.DataFrame:
    """Rank NOPLAT growth for value creators and ROIC growth for the rest."""
    required = {
        "date",
        "secid",
        "roic_wacc",
        "nopat_yoy",
        "roic_yoy",
    }
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(f"panel missing columns: {sorted(missing)}")
    valid = panel.lazy().filter(pl.col("date").is_not_null() & pl.col("roic_wacc").is_not_null())
    creator = (
        valid.filter((pl.col("roic_wacc") > 0) & pl.col("nopat_yoy").is_not_null())
        .with_columns(
            pl.col("nopat_yoy").rank("average").over("date").alias("_rank"),
            pl.len().over("date").alias("_n"),
        )
        .with_columns(
            pl.when(pl.col("_n") > 1)
            .then((pl.col("_rank") - 1.0) / (pl.col("_n") - 1.0))
            .otherwise(0.5)
            .alias("domain_growth_score"),
            pl.lit("creator").alias("domain"),
        )
        .select("date", "secid", "domain_growth_score", "domain")
    )
    improver = (
        valid.filter((pl.col("roic_wacc") <= 0) & pl.col("roic_yoy").is_not_null())
        .with_columns(
            pl.col("roic_yoy").rank("average").over("date").alias("_rank"),
            pl.len().over("date").alias("_n"),
        )
        .with_columns(
            pl.when(pl.col("_n") > 1)
            .then((pl.col("_rank") - 1.0) / (pl.col("_n") - 1.0))
            .otherwise(0.5)
            .alias("domain_growth_score"),
            pl.lit("improver").alias("domain"),
        )
        .select("date", "secid", "domain_growth_score", "domain")
    )
    return pl.concat([creator, improver], how="vertical").sort(["date", "secid"]).collect()


def attach_wacc_and_unexpected_factor(
    panel: pl.DataFrame,
    beta_series: pl.DataFrame,
    *,
    risk_free: float = 1.5207,
    risk_free_series: pl.DataFrame | None = None,
    equity_risk_premium: float = 5.1,
    fallback_debt_spread: float = 1.5,
    lookback_quarters: int = 8,
) -> pl.DataFrame:
    """Add beta, CAPM WACC, ROIC-WACC and 8-quarter unexpected factor."""
    beta = (
        beta_series.lazy()
        .sort(["secid", "date"])
        .select(
            "secid",
            pl.col("date").alias("beta_date"),
            "raw_beta",
            "adjusted_beta",
        )
    )
    joined = (
        panel.lazy()
        .sort(["secid", "report_date"])
        .join_asof(
            beta,
            left_on="report_date",
            right_on="beta_date",
            by="secid",
            strategy="backward",
            check_sortedness=False,
        )
    )
    if risk_free_series is not None and not risk_free_series.is_empty():
        rf_frame = (
            risk_free_series.lazy()
            .select(
                pl.col("date").cast(pl.Date).alias("rf_date"),
                pl.col("risk_free").cast(pl.Float64).alias("risk_free_history"),
            )
            .filter(pl.col("risk_free_history").is_not_null())
            .sort("rf_date")
        )
        joined = (
            joined.sort("report_date")
            .join_asof(
                rf_frame,
                left_on="report_date",
                right_on="rf_date",
                strategy="backward",
                check_sortedness=False,
            )
            .with_columns(pl.col("risk_free_history").fill_null(risk_free).alias("risk_free_used"))
        )
    else:
        joined = joined.with_columns(pl.lit(risk_free).alias("risk_free_used"))
    erp = equity_risk_premium
    beta_used = pl.coalesce(pl.col("adjusted_beta"), pl.lit(1.0))
    debt = pl.col("interest_bearing_debt").fill_null(0.0)
    rd_raw = (
        pl.when(
            (pl.col("ttm_interest_expense") > 0)
            & (pl.col("avg_debt") > 0)
            & pl.col("avg_debt").is_not_null()
        )
        .then(pl.col("ttm_interest_expense") / pl.col("avg_debt") * 100.0)
        .otherwise(None)
    )
    frame = joined.with_columns(
        beta_used.alias("beta_used"),
        debt.alias("debt_used"),
        (pl.col("total_equity") + debt).alias("capital_used"),
        rd_raw.alias("rd_raw"),
        (pl.col("risk_free_used") + beta_used * pl.lit(erp)).alias("cost_of_equity"),
        pl.col("tax_rate").fill_null(_STATUTORY_TAX_RATE).alias("tax_rate_used"),
    ).with_columns(
        pl.when(pl.col("rd_raw").is_not_null() & pl.col("rd_raw").is_between(0.0, 30.0))
        .then(pl.col("rd_raw"))
        .otherwise(pl.col("risk_free_used") + pl.lit(fallback_debt_spread))
        .alias("cost_of_debt"),
    )
    frame = frame.with_columns(
        pl.when(pl.col("capital_used") > 0)
        .then(
            (pl.col("total_equity") / pl.col("capital_used")) * pl.col("cost_of_equity")
            + (pl.col("debt_used") / pl.col("capital_used"))
            * pl.col("cost_of_debt")
            * (1.0 - pl.col("tax_rate_used"))
        )
        .otherwise(None)
        .alias("wacc")
    ).with_columns((pl.col("roic") - pl.col("wacc")).alias("roic_wacc"))
    window = lookback_quarters
    return (
        frame.sort(["secid", "year", "quarter"])
        .with_columns(
            pl.col("roic_wacc")
            .shift(1)
            .rolling_mean(window_size=window, min_samples=window)
            .over("secid")
            .alias("rw_mean_prev"),
            pl.col("roic_wacc")
            .shift(1)
            .rolling_std(window_size=window, min_samples=window, ddof=1)
            .over("secid")
            .alias("rw_std_prev"),
        )
        .with_columns(
            pl.when(
                (pl.col("rw_std_prev") > 0)
                & pl.col("roic_wacc").is_not_null()
                & pl.col("rw_mean_prev").is_not_null()
            )
            .then((pl.col("roic_wacc") - pl.col("rw_mean_prev")) / pl.col("rw_std_prev"))
            .otherwise(None)
            .alias("unexpected_roic_wacc")
        )
        .collect()
    )


@dataclass
class _FactorBacktestSummary:
    factor: str
    top_n: int
    min_universe: int
    periods: int
    start_date: Date | None
    end_date: Date | None
    ic_periods: int
    ic_mean: float | None
    ic_std: float | None
    ic_ir: float | None
    ic_positive: float | None
    long_total_return: float | None
    long_cagr: float | None
    long_cagr_net: float | None
    long_volatility: float | None
    long_sharpe: float | None
    long_max_drawdown: float | None
    short_cagr: float | None
    long_short_cagr: float | None
    turnover: float | None
    benchmark_cagr: float | None
    universe_cagr: float | None
    excess_vs_benchmark: float | None
    excess_vs_universe: float | None
    average_holdings: float
    timeseries: pl.DataFrame


@dataclass
class _SeriesMetrics:
    periods: int
    start_date: Date | None
    end_date: Date | None
    total_return: float | None
    cagr: float | None
    volatility: float | None
    sharpe: float | None
    max_drawdown: float | None


def _series_metrics(
    frame: pl.DataFrame,
    ret_col: str,
    *,
    risk_free_decimal: float,
    periods_per_year: float = 12.0,
) -> _SeriesMetrics:
    row = (
        frame.lazy()
        .filter(pl.col(ret_col).is_not_null() & pl.col(ret_col).is_finite())
        .sort("date")
        .with_columns((1.0 + pl.col(ret_col)).cum_prod().alias("nav"))
        .select(
            pl.len().alias("periods"),
            pl.col("date").min().alias("start_date"),
            pl.col("date").max().alias("end_date"),
            (pl.col("nav").last() - 1.0).alias("total_return"),
            (
                (pl.col("nav").last()).pow(
                    pl.lit(365.25) / (pl.col("date").max() - pl.col("date").min()).dt.total_days()
                )
                - 1.0
            ).alias("cagr"),
            (pl.col(ret_col).std(ddof=1) * pl.lit(periods_per_year).sqrt()).alias("volatility"),
            (
                (pl.col(ret_col).mean() * pl.lit(periods_per_year) - pl.lit(risk_free_decimal))
                / (pl.col(ret_col).std(ddof=1) * pl.lit(periods_per_year).sqrt())
            ).alias("sharpe"),
            (pl.col("nav") / pl.col("nav").cum_max() - 1.0).min().alias("max_drawdown"),
        )
        .collect()
        .row(0, named=True)
    )
    if int(row["periods"] or 0) == 0:
        return _SeriesMetrics(0, None, None, None, None, None, None, None)
    return _SeriesMetrics(
        periods=int(row["periods"]),
        start_date=row["start_date"],
        end_date=row["end_date"],
        total_return=row["total_return"],
        cagr=row["cagr"],
        volatility=row["volatility"],
        sharpe=row["sharpe"],
        max_drawdown=row["max_drawdown"],
    )


def run_factor_backtest(
    panel: pl.DataFrame,
    *,
    factor_col: str,
    top_n: int = 5,
    min_universe: int = 8,
    risk_free: float = 1.5207,
    periods_per_year: float = 12.0,
    cost_bps: float = 10.0,
) -> _FactorBacktestSummary:
    """Rank one factor monthly and measure top-N long-only performance."""
    required = {"date", "secid", factor_col, "fwd_ret", "bench_ret"}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(f"panel missing columns: {sorted(missing)}")
    data = (
        panel.lazy()
        .filter(
            pl.col(factor_col).is_not_null()
            & pl.col(factor_col).is_finite()
            & pl.col("fwd_ret").is_not_null()
            & pl.col("fwd_ret").is_finite()
        )
        .filter(pl.len().over("date") >= min_universe)
    )
    ranked = data.with_columns(
        pl.col(factor_col).rank("ordinal", descending=True).over("date").alias("rank"),
        pl.len().over("date").alias("n_names"),
    )
    ic = (
        ranked.select(
            "date",
            pl.col(factor_col).rank("average").over("date").alias("rank_f"),
            pl.col("fwd_ret").rank("average").over("date").alias("rank_r"),
        )
        .group_by("date")
        .agg(pl.corr("rank_f", "rank_r").alias("ic"))
    )
    top = (
        ranked.filter(pl.col("rank") <= top_n)
        .group_by("date")
        .agg(
            pl.col("fwd_ret").mean().alias("long_ret"),
            pl.len().alias("n_hold"),
        )
    )
    bottom = (
        ranked.filter(pl.col("rank") > (pl.col("n_names") - top_n))
        .group_by("date")
        .agg(pl.col("fwd_ret").mean().alias("short_ret"))
    )
    universe = ranked.group_by("date").agg(
        pl.col("fwd_ret").mean().alias("universe_ret"),
        pl.len().alias("n_universe"),
    )
    benchmark = ranked.group_by("date").agg(pl.col("bench_ret").first().alias("bench_ret"))
    weights = ranked.select(
        "date",
        "secid",
        pl.when(pl.col("rank") <= top_n).then(1.0 / top_n).otherwise(0.0).alias("weight"),
    )
    grid = ranked.select("date").unique().join(ranked.select("secid").unique(), how="cross")
    cost_frame = (
        grid.join(weights, on=["date", "secid"], how="left")
        .with_columns(pl.col("weight").fill_null(0.0))
        .sort(["secid", "date"])
        .with_columns(pl.col("weight").shift(1).fill_null(0.0).over("secid").alias("prev_weight"))
        .with_columns((pl.col("weight") - pl.col("prev_weight")).abs().alias("abs_delta"))
        .group_by("date")
        .agg(
            (pl.col("abs_delta").sum() / 2.0).alias("turnover"),
            pl.col("abs_delta").sum().alias("traded_notional"),
        )
    )
    cost_rate = float(cost_bps) / 10000.0
    ts = (
        top.join(bottom, on="date", how="inner")
        .join(universe, on="date", how="inner")
        .join(benchmark, on="date", how="left")
        .join(ic, on="date", how="left")
        .join(cost_frame, on="date", how="left")
        .with_columns(
            (
                pl.col("long_ret") - pl.col("traded_notional").fill_null(0.0) * pl.lit(cost_rate)
            ).alias("long_ret_net")
        )
        .sort("date")
        .collect()
    )
    if ts.is_empty():
        raise ValueError("no valid observations after filtering")
    rf_dec = float(risk_free) / 100.0
    long_m = _series_metrics(
        ts, "long_ret", risk_free_decimal=rf_dec, periods_per_year=periods_per_year
    )
    long_net_m = _series_metrics(
        ts, "long_ret_net", risk_free_decimal=rf_dec, periods_per_year=periods_per_year
    )
    bench_m = _series_metrics(
        ts, "bench_ret", risk_free_decimal=rf_dec, periods_per_year=periods_per_year
    )
    univ_m = _series_metrics(
        ts, "universe_ret", risk_free_decimal=rf_dec, periods_per_year=periods_per_year
    )
    short_m = _series_metrics(
        ts, "short_ret", risk_free_decimal=rf_dec, periods_per_year=periods_per_year
    )
    ic_row = (
        ts.lazy()
        .filter(pl.col("ic").is_not_null() & pl.col("ic").is_finite())
        .select(
            pl.len().alias("ic_periods"),
            pl.col("ic").mean().alias("ic_mean"),
            pl.col("ic").std(ddof=1).alias("ic_std"),
            (pl.col("ic").mean() / pl.col("ic").std(ddof=1)).alias("ic_ir"),
            ((pl.col("ic") > 0).mean() * 100.0).alias("ic_positive"),
        )
        .collect()
        .row(0, named=True)
    )
    ic_periods = int(ic_row["ic_periods"])
    if ic_periods == 0:
        ic_mean = None
        ic_std = None
        ic_ir = None
        ic_positive = None
    else:
        ic_mean = ic_row["ic_mean"]
        ic_std = ic_row["ic_std"]
        ic_ir = ic_row["ic_ir"]
        ic_positive = ic_row["ic_positive"]
    excess = None
    if long_m.cagr is not None and bench_m.cagr is not None:
        excess = long_m.cagr - bench_m.cagr
    excess_univ = None
    if long_m.cagr is not None and univ_m.cagr is not None:
        excess_univ = long_m.cagr - univ_m.cagr
    long_short = None
    if long_m.cagr is not None and short_m.cagr is not None:
        long_short = long_m.cagr - short_m.cagr
    summary_stats = (
        ts.lazy()
        .select(
            pl.col("n_hold").mean().alias("avg_holdings"),
            (pl.col("turnover").mean() * 100.0).alias("turnover"),
        )
        .collect()
        .row(0, named=True)
    )
    avg_holdings = parse_float(summary_stats["avg_holdings"]) or 0.0
    turnover = parse_float(summary_stats["turnover"])
    return _FactorBacktestSummary(
        factor=factor_col,
        top_n=top_n,
        min_universe=min_universe,
        periods=long_m.periods,
        start_date=long_m.start_date,
        end_date=long_m.end_date,
        ic_periods=ic_periods,
        ic_mean=ic_mean,
        ic_std=ic_std,
        ic_ir=ic_ir,
        ic_positive=ic_positive,
        long_total_return=long_m.total_return,
        long_cagr=long_m.cagr,
        long_cagr_net=long_net_m.cagr,
        long_volatility=long_m.volatility,
        long_sharpe=long_m.sharpe,
        long_max_drawdown=long_m.max_drawdown,
        short_cagr=short_m.cagr,
        long_short_cagr=long_short,
        turnover=turnover,
        benchmark_cagr=bench_m.cagr,
        universe_cagr=univ_m.cagr,
        excess_vs_benchmark=excess,
        excess_vs_universe=excess_univ,
        average_holdings=avg_holdings,
        timeseries=ts,
    )
