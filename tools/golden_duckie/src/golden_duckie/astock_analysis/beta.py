"""A-share equity beta estimation with Polars and TA-Lib.

Covers daily/weekly/monthly resampling, EWMA weighting, Newey-West HAC
inference, Huber robust beta, Blume/industry Bayesian shrinkage and the
long-term profile preset. Pure functions only; the server loads local bars.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime

import polars as pl
import polars_talib as ta

from golden_duckie.astock_analysis.models import (
    BetaEstimate,
    BetaHistory,
    BetaHistoryPoint,
    BetaHistorySeries,
    BetaProfile,
    BetaShrinkage,
    BetaWeighting,
)
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import format_percent
from golden_duckie.core.parse import parse_float
from golden_duckie.core.types import DATE_PERIODS, Period, SecID


@dataclass(frozen=True, slots=True)
class _OlsHacMetrics:
    slope: float | None
    standard_error: float | None
    t_stat: float | None
    r_squared: float | None
    intercept: float | None


@dataclass(frozen=True, slots=True)
class _BetaDiagnostics:
    zero_return_ratio: float | None
    limit_hit_ratio: float | None
    observations: int


def _daily_frame(frame: pl.DataFrame) -> pl.DataFrame:
    if "amount" in frame.columns:
        df = frame.lazy().select(
            pl.col("date").cast(pl.Date),
            pl.col("close").cast(pl.Float64),
            pl.col("amount").cast(pl.Float64),
        )
    else:
        df = frame.lazy().select(
            pl.col("date").cast(pl.Date),
            pl.col("close").cast(pl.Float64),
            pl.lit(None).cast(pl.Float64).alias("amount"),
        )
    return df.filter(pl.col("close").is_not_null() & (pl.col("close") > 0)).sort("date").collect()


def _resample_frame(frame: pl.DataFrame, frequency: Period) -> pl.DataFrame:
    if frequency is Period.DAILY:
        return frame.lazy().select("date", "close").collect()
    bucket = (
        pl.col("date").dt.strftime("%G-%V")
        if frequency is Period.WEEKLY
        else pl.col("date").dt.strftime("%Y-%m")
    )
    return (
        frame.lazy()
        .sort("date")
        .with_columns(bucket.alias("bucket"))
        .group_by("bucket")
        .agg(
            pl.col("date").last().alias("date"),
            pl.col("close").last().alias("close"),
        )
        .sort("date")
        .drop("bucket")
        .collect()
    )


def _align_prices(stock: pl.DataFrame, benchmark: pl.DataFrame) -> pl.DataFrame:
    return (
        stock.lazy()
        .select(pl.col("date"), pl.col("close").alias("stock"))
        .join(
            benchmark.lazy().select(pl.col("date"), pl.col("close").alias("bench")),
            on="date",
            how="inner",
        )
        .sort("date")
        .collect()
    )


def _add_beta_weights(
    returns: pl.DataFrame,
    weighting: BetaWeighting,
    ewma_half_life: float,
) -> pl.DataFrame:
    if weighting is BetaWeighting.EQUAL:
        return returns.lazy().with_columns(pl.lit(1.0).alias("w")).collect()
    if ewma_half_life <= 0:
        raise InvalidInputError("ewma_half_life must be positive")
    n = returns.height
    return (
        returns.lazy()
        .with_row_index("_idx")
        .with_columns(
            (-pl.lit(2.0).log() * (pl.lit(n - 1) - pl.col("_idx")) / pl.lit(ewma_half_life))
            .exp()
            .alias("_w")
        )
        .with_columns((pl.col("_w") / pl.col("_w").sum()).alias("w"))
        .drop("_idx", "_w")
        .collect()
    )


def _ols_hac_metrics(
    returns: pl.DataFrame,
    *,
    weighting: BetaWeighting = BetaWeighting.EQUAL,
    ewma_half_life: float = 63.0,
) -> _OlsHacMetrics:
    """Weighted OLS slope, Newey-West HAC SE, t-stat, R-squared and intercept."""
    n = returns.height
    if n < 3:
        return _OlsHacMetrics(None, None, None, None, None)
    weighted = _add_beta_weights(returns, weighting, ewma_half_life)
    base = (
        weighted.lazy()
        .select(
            pl.col("x").cast(pl.Float64),
            pl.col("y").cast(pl.Float64),
            pl.col("w").cast(pl.Float64),
        )
        .with_columns(
            ((pl.col("w") * pl.col("x")).sum() / pl.col("w").sum()).alias("mean_x"),
            ((pl.col("w") * pl.col("y")).sum() / pl.col("w").sum()).alias("mean_y"),
        )
        .with_columns(
            (pl.col("x") - pl.col("mean_x")).alias("dx"),
            (pl.col("y") - pl.col("mean_y")).alias("dy"),
        )
    )
    moments = (
        base.select(
            pl.col("mean_x").first(),
            pl.col("mean_y").first(),
            (pl.col("w") * pl.col("dx") * pl.col("dy")).sum().alias("sxy"),
            (pl.col("w") * pl.col("dx").pow(2)).sum().alias("sxx"),
        )
        .with_columns(
            pl.when(pl.col("sxx") > 0)
            .then(pl.col("sxy") / pl.col("sxx"))
            .otherwise(None)
            .alias("slope")
        )
        .with_columns((pl.col("mean_y") - pl.col("slope") * pl.col("mean_x")).alias("intercept"))
    )
    detailed = (
        base.join(moments, how="cross")
        .with_columns(
            (pl.col("y") - pl.col("intercept") - pl.col("slope") * pl.col("x")).alias("resid")
        )
        .with_columns((pl.col("w") * pl.col("dx") * pl.col("resid")).alias("z"))
    )
    if weighting is BetaWeighting.EQUAL:
        fit = detailed.select(
            pl.col("slope").first().alias("slope"),
            pl.col("intercept").first().alias("intercept"),
            (pl.col("w") * pl.col("dx").pow(2)).sum().alias("sxx"),
            ta.correl(pl.col("x"), pl.col("y"), timeperiod=n).last().alias("corr"),
        ).with_columns(
            pl.when(pl.col("corr").is_finite())
            .then(pl.col("corr").pow(2))
            .otherwise(None)
            .alias("r2")
        )
    else:
        fit = detailed.select(
            pl.col("slope").first().alias("slope"),
            pl.col("intercept").first().alias("intercept"),
            (pl.col("w") * pl.col("dx").pow(2)).sum().alias("sxx"),
            (pl.col("w") * pl.col("resid").pow(2)).sum().alias("ss_res"),
            (pl.col("w") * pl.col("dy").pow(2)).sum().alias("ss_tot"),
        ).with_columns(
            pl.when(pl.col("ss_tot") > 0)
            .then(1.0 - pl.col("ss_res") / pl.col("ss_tot"))
            .otherwise(None)
            .alias("r2")
        )
    lag = max(1, min(n - 1, math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0))))
    gamma_exprs = [((pl.col("z") * pl.col("z")).sum()).alias("g0")]
    for lag_i in range(1, lag + 1):
        gamma_exprs.append(((pl.col("z") * pl.col("z").shift(lag_i)).sum()).alias(f"g{lag_i}"))
    gamma = detailed.select(gamma_exprs)
    lrv_expr = pl.col("g0")
    for lag_i in range(1, lag + 1):
        lrv_expr = lrv_expr + pl.col(f"g{lag_i}") * (
            pl.lit(2.0) * (pl.lit(1.0) - pl.lit(lag_i) / (pl.lit(lag) + pl.lit(1.0)))
        )
    long_run = gamma.select(
        pl.when(lrv_expr > 0).then(lrv_expr).otherwise(pl.lit(0.0)).alias("long_run")
    )
    final = (
        fit.join(long_run, how="cross")
        .with_columns((pl.col("long_run") / (pl.col("sxx").pow(2))).alias("var_beta"))
        .with_columns(pl.col("var_beta").sqrt().alias("se"))
        .with_columns(
            pl.when(pl.col("se") > 0)
            .then(pl.col("slope") / pl.col("se"))
            .otherwise(None)
            .alias("t_stat")
        )
    )
    row = final.collect().row(0, named=True)
    return _OlsHacMetrics(
        slope=parse_float(row["slope"]),
        standard_error=parse_float(row["se"]),
        t_stat=parse_float(row["t_stat"]),
        r_squared=parse_float(row["r2"]),
        intercept=parse_float(row["intercept"]),
    )


def _huber_beta(
    returns: pl.DataFrame,
    *,
    weighting: BetaWeighting = BetaWeighting.EQUAL,
    ewma_half_life: float = 63.0,
) -> float | None:
    """Weighted Huber-loss robust beta as a sensitivity check (Polars IRLS)."""
    if returns.height < 3:
        return None
    ols = _ols_hac_metrics(returns, weighting=weighting, ewma_half_life=ewma_half_life)
    if ols.slope is None:
        return None
    beta = ols.slope
    alpha = ols.intercept if ols.intercept is not None else 0.0
    base = (
        _add_beta_weights(returns, weighting, ewma_half_life)
        .lazy()
        .select(
            pl.col("x").cast(pl.Float64),
            pl.col("y").cast(pl.Float64),
            pl.col("w").cast(pl.Float64).alias("base_w"),
        )
    )
    for _ in range(20):
        details = base.with_columns(
            (pl.col("y") - pl.lit(alpha) - pl.lit(beta) * pl.col("x")).alias("resid")
        ).with_columns(pl.col("resid").abs().alias("abs_res"))
        median_abs_res = parse_float(details.select(pl.col("abs_res").median()).collect().item())
        scale = median_abs_res * 1.4826 if median_abs_res is not None else None
        if scale is None or scale <= 0:
            break
        cutoff = scale * 1.345
        w_expr = pl.col("base_w") * (
            pl.when(pl.col("abs_res") <= cutoff).then(1.0).otherwise(cutoff / pl.col("abs_res"))
        )
        moments = (
            details.with_columns(w_expr.alias("w"))
            .select(
                (pl.col("w") * pl.col("x")).sum().alias("swx"),
                (pl.col("w") * pl.col("y")).sum().alias("swy"),
                (pl.col("w") * pl.col("x") * pl.col("x")).sum().alias("swxx"),
                (pl.col("w") * pl.col("x") * pl.col("y")).sum().alias("swxy"),
                pl.col("w").sum().alias("sw"),
            )
            .with_columns(
                (
                    (pl.col("swxy") - pl.col("swx") * pl.col("swy") / pl.col("sw"))
                    / (pl.col("swxx") - pl.col("swx").pow(2) / pl.col("sw"))
                ).alias("beta")
            )
            .with_columns(
                ((pl.col("swy") - pl.col("beta") * pl.col("swx")) / pl.col("sw")).alias("alpha")
            )
        )
        new_beta = parse_float(moments.select(pl.col("beta")).collect().item())
        new_alpha = parse_float(moments.select(pl.col("alpha")).collect().item())
        if new_beta is None or new_alpha is None:
            break
        diff = abs(new_beta - beta)
        beta, alpha = new_beta, new_alpha
        if diff < 1e-10:
            break
    return beta


def _choose_beta_frequency(
    stock_frame: pl.DataFrame,
    benchmark_frame: pl.DataFrame,
    frequency: Period | None,
    window: int | None,
) -> tuple[Period, int]:
    if frequency is None:
        daily_aligned = _align_prices(stock_frame, benchmark_frame)
        daily_returns_lf = (
            daily_aligned.lazy()
            .select(
                pl.col("bench").pct_change().alias("x"),
                pl.col("stock").pct_change().alias("y"),
            )
            .drop_nulls()
        )
        zero_high = bool(
            daily_returns_lf.tail(252)
            .select((pl.col("y").abs() < 1e-12).mean() >= 5e-2)
            .collect()
            .item()
        )
        illiquid = bool(
            stock_frame.lazy()
            .tail(60)
            .select(pl.col("amount").median() < 100_000_000.0)
            .collect()
            .item()
        )
        weekly_stock = _resample_frame(stock_frame, Period.WEEKLY)
        weekly_bench = _resample_frame(benchmark_frame, Period.WEEKLY)
        weekly_common = _align_prices(weekly_stock, weekly_bench).height
        if daily_aligned.height < 253 or zero_high or illiquid:
            chosen_frequency = Period.WEEKLY
            chosen_window = window or 52
            if chosen_window + 1 > weekly_common:
                monthly_stock = _resample_frame(stock_frame, Period.MONTHLY)
                monthly_bench = _resample_frame(benchmark_frame, Period.MONTHLY)
                monthly_common = _align_prices(monthly_stock, monthly_bench).height
                if monthly_common >= 37:
                    chosen_frequency = Period.MONTHLY
                    chosen_window = window or 36
        else:
            chosen_frequency = Period.DAILY
            chosen_window = window or 252
    else:
        chosen_frequency = frequency
        chosen_window = (
            window
            or {
                Period.DAILY: 252,
                Period.WEEKLY: 52,
                Period.MONTHLY: 36,
            }[chosen_frequency]
        )
    return chosen_frequency, chosen_window


def _date_bound(frame: pl.LazyFrame, *, minimum: bool) -> Date | None:
    expr = pl.col("date").min() if minimum else pl.col("date").max()
    value = frame.select(expr).collect().item()
    if isinstance(value, DateTime):
        return value.date()
    if isinstance(value, Date):
        return value
    return None


def _align_beta_window(
    stock_frame: pl.DataFrame,
    benchmark_frame: pl.DataFrame,
    chosen_frequency: Period,
) -> tuple[pl.DataFrame, Date | None, Date | None, float | None]:
    stock_resampled = _resample_frame(stock_frame, chosen_frequency)
    bench_resampled = _resample_frame(benchmark_frame, chosen_frequency)
    aligned = _align_prices(stock_resampled, bench_resampled)
    aligned_lf = aligned.lazy()
    sample_start = _date_bound(aligned_lf, minimum=True) if aligned.height else None
    sample_end = _date_bound(aligned_lf, minimum=False) if aligned.height else None
    bench_lf = bench_resampled.lazy()
    bench_in_range_lf = (
        bench_lf.filter(pl.col("date").is_between(sample_start, sample_end))
        if aligned.height
        else bench_lf.head(0)
    )
    num_missing_stats = (
        bench_in_range_lf.join(
            aligned_lf.select("date").with_columns(pl.lit(True).alias("_present")),
            on="date",
            how="left",
        )
        .select(
            pl.len().alias("num_rows_total"),
            pl.col("_present").is_null().sum().alias("num_missing"),
        )
        .collect()
        .row(0, named=True)
    )
    missing_total = int(num_missing_stats["num_rows_total"] or 0)
    missing_ratio = (
        round(float(num_missing_stats["num_missing"] or 0) / missing_total, 4)
        if missing_total > 0
        else None
    )
    return aligned, sample_start, sample_end, missing_ratio


@dataclass(frozen=True, slots=True)
class _BetaCoreStats:
    returns: pl.DataFrame
    start_date: Date | None
    end_date: Date | None
    raw_beta: float | None
    ols_beta: float | None
    se: float | None
    t_stat: float | None
    r2: float | None
    robust_beta: float | None
    diagnostics: _BetaDiagnostics


def _beta_core_stats(
    aligned: pl.DataFrame,
    chosen_window: int,
    weighting: BetaWeighting,
    ewma_half_life: float,
    warnings: list[str],
) -> _BetaCoreStats:
    returns = (
        aligned.lazy()
        .select(
            pl.col("date"),
            pl.col("bench").pct_change().alias("x"),
            pl.col("stock").pct_change().alias("y"),
        )
        .drop_nulls()
        .tail(chosen_window)
        .collect()
    )
    start_date_value = returns.select(pl.col("date").min()).item() if returns.height else None
    end_date_value = returns.select(pl.col("date").max()).item() if returns.height else None
    raw_beta: float | None = None
    if weighting is BetaWeighting.EQUAL:
        raw_beta = parse_float(
            aligned.lazy()
            .select(ta.beta(pl.col("bench"), pl.col("stock"), timeperiod=chosen_window).last())
            .collect()
            .item()
        )
        if raw_beta is None or not math.isfinite(raw_beta):
            raw_beta = None
            warnings.append("polars_talib_beta_nonfinite;fallback_ols")
    ols = _ols_hac_metrics(returns, weighting=weighting, ewma_half_life=ewma_half_life)
    ols_beta = ols.slope
    se = ols.standard_error
    t_stat = ols.t_stat
    r2 = ols.r_squared
    if raw_beta is None:
        raw_beta = ols_beta
    robust_beta = _huber_beta(returns, weighting=weighting, ewma_half_life=ewma_half_life)
    diagnostics_row = (
        returns.lazy()
        .select(
            pl.col("y").abs().lt(1e-12).mean().round(4).alias("zero_ratio"),
            pl.col("y").abs().ge(9.5e-2).mean().round(4).alias("limit_ratio"),
            pl.len().alias("observations"),
        )
        .collect()
        .row(0, named=True)
    )
    diagnostics = _BetaDiagnostics(
        zero_return_ratio=parse_float(diagnostics_row["zero_ratio"]),
        limit_hit_ratio=parse_float(diagnostics_row["limit_ratio"]),
        observations=int(diagnostics_row["observations"]),
    )
    return _BetaCoreStats(
        returns=returns,
        start_date=start_date_value,
        end_date=end_date_value,
        raw_beta=raw_beta,
        ols_beta=ols_beta,
        se=se,
        t_stat=t_stat,
        r2=r2,
        robust_beta=robust_beta,
        diagnostics=diagnostics,
    )


def estimate_beta(
    secid: SecID,
    *,
    name: str | None,
    benchmark_secid: SecID,
    stock_daily: pl.DataFrame,
    benchmark_daily: pl.DataFrame,
    frequency: Period | None = None,
    window: int | None = None,
    weighting: BetaWeighting = BetaWeighting.EQUAL,
    ewma_half_life: float = 63.0,
    shrinkage_method: BetaShrinkage = BetaShrinkage.AUTO,
    industry_prior_beta: float | None = None,
    prior_variance: float = 0.25,
    profile: BetaProfile = BetaProfile.STANDARD,
) -> BetaEstimate:
    """Estimate A-share beta with Polars resampling, HAC SE and shrinkage."""
    warnings: list[str] = []
    if frequency is not None:
        frequency = Period(frequency)
        if frequency not in DATE_PERIODS:
            raise InvalidInputError("beta frequency must be daily, weekly or monthly")
    weighting = BetaWeighting(weighting)
    shrinkage_method = BetaShrinkage(shrinkage_method)
    profile = BetaProfile(profile)
    if profile is BetaProfile.LONG_TERM:
        frequency = Period.DAILY
        window = 252
        weighting = BetaWeighting.EWMA
        if shrinkage_method is BetaShrinkage.AUTO:
            shrinkage_method = BetaShrinkage.INDUSTRY_BAYES
        warnings.append("beta_profile_long_term_applied;daily252;ewma;industry_bayes")
    stock_frame = _daily_frame(stock_daily)
    benchmark_frame = _daily_frame(benchmark_daily)
    chosen_frequency, chosen_window = _choose_beta_frequency(
        stock_frame, benchmark_frame, frequency, window
    )
    aligned, sample_start, sample_end, missing_ratio = _align_beta_window(
        stock_frame, benchmark_frame, chosen_frequency
    )
    if aligned.height < chosen_window + 1:
        warnings.append(f"insufficient_price_rows:{aligned.height}<window+1={chosen_window + 1}")
        return _beta_insufficient(
            secid,
            name,
            benchmark_secid,
            chosen_frequency,
            chosen_window,
            aligned.height,
            sample_start,
            sample_end,
            missing_ratio,
            warnings,
        )
    stats = _beta_core_stats(aligned, chosen_window, weighting, ewma_half_life, warnings)
    start_date_value = stats.start_date
    end_date_value = stats.end_date
    raw_beta = stats.raw_beta
    se = stats.se
    t_stat = stats.t_stat
    r2 = stats.r2
    robust_beta = stats.robust_beta
    diagnostics = stats.diagnostics
    zero_ratio = diagnostics.zero_return_ratio
    limit_ratio = diagnostics.limit_hit_ratio
    n_obs = diagnostics.observations
    if zero_ratio is not None and zero_ratio >= 5e-2:
        warnings.append(f"zero_return_ratio_high:{format_percent(zero_ratio)}")
    if limit_ratio is not None and limit_ratio >= 5e-2:
        warnings.append(f"limit_hit_or_extreme_return_ratio_high:{format_percent(limit_ratio)}")
    if missing_ratio is not None and missing_ratio >= 5e-2:
        warnings.append(f"missing_stock_bars_vs_benchmark:{format_percent(missing_ratio)}")

    method = shrinkage_method
    if method is BetaShrinkage.AUTO:
        method = (
            BetaShrinkage.INDUSTRY_BAYES if industry_prior_beta is not None else BetaShrinkage.BLUME
        )
    elif method is BetaShrinkage.INDUSTRY_BAYES and industry_prior_beta is None:
        method = BetaShrinkage.BLUME
        warnings.append("industry_prior_missing;fallback_blume")
    prior: float | None
    weight: float
    adjusted_beta: float | None
    if method is BetaShrinkage.BLUME:
        prior = 1.0
        weight = 0.67
        adjusted_beta = raw_beta * 0.67 + 0.33 if raw_beta is not None else None
    elif method is BetaShrinkage.INDUSTRY_BAYES:
        prior = industry_prior_beta if industry_prior_beta is not None else 1.0
        weight = (
            1.0 / (1.0 + se**2 / prior_variance)
            if se is not None and se > 0 and prior_variance > 0
            else 0.7
        )
        adjusted_beta = weight * raw_beta + (1.0 - weight) * prior if raw_beta is not None else None
    else:
        adjusted_beta = raw_beta
        prior = None
        weight = 1.0
    status = raw_beta is not None
    return BetaEstimate(
        ok=status,
        secid=secid,
        name=name,
        benchmark_secid=benchmark_secid,
        frequency=chosen_frequency,
        window=chosen_window,
        num_observations=n_obs,
        start_date=start_date_value,
        end_date=end_date_value,
        raw_beta=raw_beta,
        adjusted_beta=adjusted_beta,
        robust_beta=robust_beta,
        standard_error=se,
        t_stat=t_stat,
        r_squared=r2,
        shrinkage_method=method,
        shrinkage_prior=prior,
        shrinkage_weight=weight,
        zero_return_ratio=zero_ratio,
        limit_hit_ratio=limit_ratio,
        missing_ratio=missing_ratio,
        warnings=warnings,
        weighting=weighting,
        ewma_half_life=ewma_half_life if weighting is BetaWeighting.EWMA else None,
    )


def _beta_insufficient(
    secid: SecID,
    name: str | None,
    benchmark_secid: SecID,
    frequency: Period,
    window: int,
    num_observations: int,
    start_date: Date | None,
    end_date: Date | None,
    missing_ratio: float | None,
    warnings: list[str],
) -> BetaEstimate:
    return BetaEstimate(
        ok=False,
        secid=secid,
        name=name,
        benchmark_secid=benchmark_secid,
        frequency=frequency,
        window=window,
        num_observations=num_observations,
        start_date=start_date,
        end_date=end_date,
        raw_beta=None,
        adjusted_beta=None,
        robust_beta=None,
        standard_error=None,
        t_stat=None,
        r_squared=None,
        shrinkage_method=BetaShrinkage.NONE,
        shrinkage_prior=None,
        shrinkage_weight=None,
        zero_return_ratio=None,
        limit_hit_ratio=None,
        missing_ratio=missing_ratio,
        warnings=warnings,
    )


def _rolling_beta_frame(aligned: pl.DataFrame, window: int) -> pl.DataFrame:
    aligned_lf = aligned.lazy()
    beta = aligned_lf.select(
        pl.col("date"),
        ta.beta(pl.col("bench"), pl.col("stock"), timeperiod=window).alias("beta"),
    )
    corr = aligned_lf.select(
        pl.col("date"),
        ta.correl(
            pl.col("bench").pct_change(),
            pl.col("stock").pct_change(),
            timeperiod=window,
        )
        .pow(2)
        .clip(lower_bound=0.0, upper_bound=1.0)
        .alias("r2"),
    )
    return (
        beta.join(corr, on="date", how="left")
        .filter(pl.col("beta").is_not_null() & pl.col("beta").is_finite())
        .sort("date")
        .collect()
    )


def _compute_beta_history_series(
    aligned: pl.DataFrame,
    frequency: Period,
    window: int,
    tail_points: int,
) -> BetaHistorySeries | None:
    rolling = _rolling_beta_frame(aligned, window)
    if rolling.is_empty():
        return None
    stats = (
        rolling.lazy()
        .with_columns(
            pl.when(pl.col("beta") > 0)
            .then(1)
            .when(pl.col("beta") < 0)
            .then(-1)
            .otherwise(0)
            .alias("_sign")
        )
        .select(
            pl.col("beta").min().alias("beta_min"),
            pl.col("beta").max().alias("beta_max"),
            pl.col("beta").mean().alias("beta_mean"),
            pl.col("beta").std(ddof=1).alias("beta_std"),
            ((pl.col("_sign") * pl.col("_sign").shift(1)) < 0)
            .fill_null(False)
            .sum()
            .alias("num_sign_flips"),
            (pl.col("_sign") > 0).sum().alias("num_points_positive"),
            (pl.col("_sign") < 0).sum().alias("num_points_negative"),
            pl.col("r2").min().alias("r2_min"),
            pl.col("r2").max().alias("r2_max"),
        )
        .collect()
        .row(0, named=True)
    )
    latest_row = rolling.tail(1).row(0, named=True)
    returns = (
        aligned.lazy()
        .select(
            pl.col("date"),
            pl.col("bench").pct_change().alias("x"),
            pl.col("stock").pct_change().alias("y"),
        )
        .drop_nulls()
        .tail(window)
        .collect()
    )
    ols = (
        _ols_hac_metrics(returns, weighting=BetaWeighting.EQUAL, ewma_half_life=63.0)
        if returns.height >= 3
        else None
    )
    shown = rolling.tail(tail_points)
    points: list[BetaHistoryPoint] = []
    for row in shown.iter_rows(named=True):
        date_value = row["date"]
        beta_value = parse_float(row["beta"])
        if isinstance(date_value, Date) and beta_value is not None:
            points.append(BetaHistoryPoint(date=date_value, beta=beta_value))
    first_raw = rolling["date"][0]
    last_raw = rolling["date"][-1]
    return BetaHistorySeries(
        frequency=frequency,
        window=window,
        num_points_total=rolling.height,
        num_points_returned=shown.height,
        truncated=rolling.height > shown.height,
        first_date=first_raw if isinstance(first_raw, Date) else None,
        last_date=last_raw if isinstance(last_raw, Date) else None,
        latest_beta=parse_float(latest_row["beta"]),
        beta_min=parse_float(stats["beta_min"]),
        beta_max=parse_float(stats["beta_max"]),
        beta_mean=parse_float(stats["beta_mean"]),
        beta_std=parse_float(stats["beta_std"]),
        num_sign_flips=int(stats["num_sign_flips"] or 0),
        num_points_positive=int(stats["num_points_positive"] or 0),
        num_points_negative=int(stats["num_points_negative"] or 0),
        latest_r2=parse_float(latest_row["r2"]),
        r2_min=parse_float(stats["r2_min"]),
        r2_max=parse_float(stats["r2_max"]),
        latest_se=ols.standard_error if ols is not None else None,
        latest_t_stat=ols.t_stat if ols is not None else None,
        num_observations_latest=returns.height,
        points=points,
    )


def compute_beta_history(
    secid: SecID,
    *,
    name: str | None,
    benchmark_secid: SecID,
    stock_daily: pl.DataFrame,
    benchmark_daily: pl.DataFrame,
    daily_windows: Sequence[int] = (120, 252),
    weekly_window: int | None = 52,
    monthly_window: int | None = None,
    tail_points: int = 250,
) -> BetaHistory:
    """Compute rolling beta series and stability summaries from local prices."""
    warnings: list[str] = []
    if tail_points < 1:
        raise InvalidInputError("tail_points must be >= 1")
    specs: list[tuple[Period, int]] = []
    seen: set[tuple[Period, int]] = set()
    for raw_window in daily_windows:
        window = int(raw_window)
        if window < 2:
            raise InvalidInputError("daily beta windows must be >= 2")
        key = (Period.DAILY, window)
        if key not in seen:
            seen.add(key)
            specs.append(key)
    if weekly_window is not None:
        if weekly_window < 2:
            raise InvalidInputError("weekly_window must be >= 2")
        key = (Period.WEEKLY, int(weekly_window))
        if key not in seen:
            seen.add(key)
            specs.append(key)
    if monthly_window is not None:
        if monthly_window < 2:
            raise InvalidInputError("monthly_window must be >= 2")
        key = (Period.MONTHLY, int(monthly_window))
        if key not in seen:
            seen.add(key)
            specs.append(key)
    if not specs:
        warnings.append("no_beta_history_windows_requested")
    stock_frame = _daily_frame(stock_daily)
    benchmark_frame = _daily_frame(benchmark_daily)
    series: list[BetaHistorySeries] = []
    for frequency, window in specs:
        stock_resampled = _resample_frame(stock_frame, frequency)
        benchmark_resampled = _resample_frame(benchmark_frame, frequency)
        aligned = _align_prices(stock_resampled, benchmark_resampled)
        if aligned.height < window + 1:
            warnings.append(f"insufficient_price_rows:{frequency.value}:{window}:{aligned.height}")
            continue
        history = _compute_beta_history_series(aligned, frequency, window, tail_points)
        if history is None:
            warnings.append(f"no_finite_beta_points:{frequency.value}:{window}")
            continue
        series.append(history)
    cross_frequency_diff: float | None = None
    cross_frequency_note = ""
    daily_series = [item for item in series if item.frequency is Period.DAILY]
    weekly_series = [item for item in series if item.frequency is Period.WEEKLY]
    if daily_series and weekly_series:
        daily_pick = max(daily_series, key=lambda item: item.window)
        weekly_pick = weekly_series[0]
        if daily_pick.latest_beta is not None and weekly_pick.latest_beta is not None:
            cross_frequency_diff = round(daily_pick.latest_beta - weekly_pick.latest_beta, 4)
            cross_frequency_note = (
                f"日频（窗口 {daily_pick.window}）最新 {daily_pick.latest_beta:.4f} vs "
                f"周频（窗口 {weekly_pick.window}）最新 {weekly_pick.latest_beta:.4f}，"
                f"差值 {cross_frequency_diff:+.4f}"
            )
    if not series:
        warnings.append("no_beta_history_series_computed")
    return BetaHistory(
        ok=bool(series),
        secid=secid,
        name=name,
        benchmark_secid=benchmark_secid,
        series=series,
        cross_frequency_diff=cross_frequency_diff,
        cross_frequency_note=cross_frequency_note,
        warnings=warnings,
    )
