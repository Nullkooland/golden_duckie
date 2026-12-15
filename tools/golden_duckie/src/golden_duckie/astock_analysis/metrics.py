#!/usr/bin/env python
"""Non-indicator price calculations for locally stored A-share K-lines.

Everything here exists so that no agent has to do arithmetic in its head:
window returns, drawdowns, distance to price levels and relative performance
between instruments are all computed from the Parquet store owned by
astock_data.

    .venv/bin/python metrics.py window 1.601899 --start 2026-09-29 --end 2026-11-03
    .venv/bin/python metrics.py level 1.601168 --levels 29.56,30.22,32.13
    .venv/bin/python metrics.py compare 1.601899 1.601168 --bars 20
"""

import math
from collections.abc import Mapping, Sequence
from datetime import date as Date

import polars as pl
import polars_talib as ta

from golden_duckie.astock_analysis.models import (
    ComparisonRecord,
    LevelDirection,
    LevelDistance,
    PerformanceComparison,
    PriceLevel,
    PriceReference,
    WindowRange,
    WindowStats,
)
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import format_text
from golden_duckie.core.parse import parse_bar_timestamp, parse_float, parse_int
from golden_duckie.core.types import Adjust, BarTimestamp, Period, SecID


def _select_window(
    frame: pl.DataFrame,
    start: Date | None,
    end: Date | None,
    bars: int | None,
) -> pl.DataFrame:
    """Slice a frame by explicit dates (inclusive) or by the last N bars."""
    if bars is not None:
        if start or end:
            raise InvalidInputError("use either bars or start/end, not both")
        if bars < 2:
            raise InvalidInputError("bars must be at least 2")
        return frame.lazy().tail(bars).collect()

    if not start and not end:
        raise InvalidInputError("provide start/end (ISO YYYY-MM-DD) or bars")
    if start and end and start > end:
        raise InvalidInputError("start must be on or before end")

    day = pl.col("timestamp").cast(pl.Date)
    condition: pl.Expr | None = None
    if start:
        condition = day >= start
    if end:
        end_condition = day <= end
        condition = end_condition if condition is None else condition & end_condition
    return frame if condition is None else frame.lazy().filter(condition).collect()


def _mean(series: pl.Series) -> float | None:
    """Mean of finite values inside one lazy Polars plan, or None."""
    value = (
        series.to_frame("value")
        .lazy()
        .select(pl.col("value").cast(pl.Float64).drop_nulls().drop_nans().mean())
        .collect()
        .item()
    )
    return parse_float(value)


def _sum(series: pl.Series) -> float | None:
    """Sum of finite values inside one lazy Polars plan, or None."""
    row = (
        series.to_frame("value")
        .lazy()
        .select(
            pl.col("value").cast(pl.Float64).drop_nulls().drop_nans().len().alias("num_values"),
            pl.col("value").cast(pl.Float64).drop_nulls().drop_nans().sum().alias("total"),
        )
        .collect()
        .row(0, named=True)
    )
    if int(row["num_values"] or 0) == 0:
        return None
    return parse_float(row["total"])


def _round(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    number = float(value)
    if math.isnan(number) or math.isinf(number):
        return None
    return round(number, digits)


def compute_window_stats(
    frame: pl.DataFrame,
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    start: Date | None = None,
    end: Date | None = None,
    bars: int | None = None,
) -> WindowStats:
    """Return the arithmetic of one price window (return, extremes, drawdown)."""
    selected = _select_window(frame, start, end, bars)
    if selected.height < 2:
        first, last = (
            format_text(frame["timestamp"][0]),
            format_text(frame["timestamp"][-1]),
        )
        raise InvalidInputError(
            f"window has {selected.height} bar(s); need at least 2. "
            f"stored range is {first} → {last}"
        )

    summary = (
        selected.lazy()
        .select(
            pl.col("name").first().alias("name"),
            pl.col("timestamp").first().alias("start_timestamp"),
            pl.col("timestamp").last().alias("end_timestamp"),
            pl.col("close").first().cast(pl.Float64).alias("start_close"),
            pl.col("close").last().cast(pl.Float64).alias("end_close"),
            pl.col("high").max().cast(pl.Float64).alias("high"),
            pl.col("low").min().cast(pl.Float64).alias("low"),
            pl.col("high").arg_max().cast(pl.Int64).alias("high_idx"),
            pl.col("low").arg_min().cast(pl.Int64).alias("low_idx"),
            (pl.col("close").last() / pl.col("close").first() - 1.0).alias("return_ratio"),
            (pl.col("high").max() / pl.col("low").min() - 1.0).alias("range"),
            (pl.col("close").last() / pl.col("high").max() - 1.0).alias("from_high"),
            (pl.col("close").last() / pl.col("low").min() - 1.0).alias("from_low"),
            (pl.col("close") / pl.col("close").cum_max() - 1.0).min().alias("max_drawdown"),
            (pl.col("close") / pl.col("close").cum_min() - 1.0).max().alias("max_runup"),
            (pl.col("close").diff() / pl.col("close").shift(1)).std().alias("bar_std"),
            (pl.col("close").diff() > 0).sum().alias("num_up_bars"),
            (pl.col("close").diff() < 0).sum().alias("num_down_bars"),
            (pl.col("close").diff() == 0).sum().alias("num_flat_bars"),
            pl.col("volume").cast(pl.Float64).drop_nulls().drop_nans().mean().alias("avg_volume"),
            pl.col("amount").cast(pl.Float64).drop_nulls().drop_nans().mean().alias("avg_amount"),
            pl.col("amount").cast(pl.Float64).drop_nulls().drop_nans().sum().alias("total_amount"),
            pl.col("amount").cast(pl.Float64).drop_nulls().drop_nans().len().alias("amount_count"),
            pl.col("turnover_rate")
            .cast(pl.Float64)
            .drop_nulls()
            .drop_nans()
            .mean()
            .alias("avg_turnover"),
        )
        .collect()
        .row(0, named=True)
    )
    high_idx = parse_int(summary["high_idx"])
    low_idx = parse_int(summary["low_idx"])
    if high_idx is None or low_idx is None:
        raise InvalidInputError("window has no finite high/low")
    drawdown = summary["max_drawdown"]
    runup = summary["max_runup"]

    window = WindowRange(
        num_bars=selected.height,
        start_timestamp=parse_bar_timestamp(summary["start_timestamp"]),
        end_timestamp=parse_bar_timestamp(summary["end_timestamp"]),
        start_close=_round(parse_float(summary["start_close"])),
        end_close=_round(parse_float(summary["end_close"])),
    )
    return WindowStats(
        ok=True,
        name=str(summary["name"] or secid),
        secid=secid,
        period=period,
        adjust=adjust,
        window=window,
        return_ratio=_round(parse_float(summary["return_ratio"]), 6),
        high=_round(parse_float(summary["high"])),
        high_timestamp=parse_bar_timestamp(selected["timestamp"][high_idx]),
        low=_round(parse_float(summary["low"])),
        low_timestamp=parse_bar_timestamp(selected["timestamp"][low_idx]),
        range=_round(parse_float(summary["range"]), 6),
        from_high=_round(parse_float(summary["from_high"]), 6),
        from_low=_round(parse_float(summary["from_low"]), 6),
        max_drawdown=_round(parse_float(drawdown) if drawdown is not None else 0.0, 6),
        max_runup=_round(parse_float(runup) if runup is not None else 0.0, 6),
        bar_std=_round(parse_float(summary["bar_std"]), 6),
        num_up_bars=int(summary["num_up_bars"] or 0),
        num_down_bars=int(summary["num_down_bars"] or 0),
        num_flat_bars=int(summary["num_flat_bars"] or 0),
        avg_volume=_round(parse_float(summary["avg_volume"])),
        avg_amount=_round(parse_float(summary["avg_amount"])),
        total_amount=_round(
            parse_float(summary["total_amount"]) if int(summary["amount_count"] or 0) > 0 else None
        ),
        avg_turnover=_round(parse_float(summary["avg_turnover"]), 6),
    )


def compute_price_level_distance(
    frame: pl.DataFrame,
    secid: SecID,
    levels: Sequence[float],
    price: float | None = None,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
) -> LevelDistance:
    """Return the percentage / ATR distance from a reference price to levels."""
    if not levels:
        raise InvalidInputError("levels must contain at least one price")
    if len(levels) > 50:
        raise InvalidInputError("at most 50 levels per call")

    last = frame.row(-1, named=True)
    ref = float(price) if price is not None else float(last["close"])
    if ref <= 0:
        raise InvalidInputError("reference price must be positive")

    level_values = [float(raw_level) for raw_level in levels]
    if any(level <= 0 for level in level_values):
        raise InvalidInputError("levels must be positive prices")
    atr: float | None = None
    if frame.height >= 15:
        atr_raw = (
            frame.lazy()
            .select(ta.atr(pl.col("high"), pl.col("low"), pl.col("close")).last())
            .collect()
            .item()
        )
        atr = parse_float(atr_raw)

    atr_expr = pl.lit(atr) if atr is not None else pl.lit(None, dtype=pl.Float64)
    level_rows = (
        pl.DataFrame({"level": level_values})
        .lazy()
        .select(
            pl.col("level").cast(pl.Float64).round(4).alias("level"),
            pl.when(pl.col("level") >= ref)
            .then(pl.lit(LevelDirection.ABOVE.value))
            .otherwise(pl.lit(LevelDirection.BELOW.value))
            .alias("direction"),
            (pl.col("level") / ref - 1.0).round(6).alias("distance"),
            pl.when(atr_expr.is_not_null() & (atr_expr != 0.0))
            .then((pl.col("level") - ref) / atr_expr)
            .otherwise(None)
            .round(4)
            .alias("atr_multiple"),
        )
        .collect()
    )
    rows = [
        PriceLevel(
            level=row["level"],
            direction=LevelDirection(row["direction"]),
            distance=row["distance"],
            atr_multiple=row["atr_multiple"],
        )
        for row in level_rows.iter_rows(named=True)
    ]

    above = [row for row in rows if row.direction is LevelDirection.ABOVE]
    below = [row for row in rows if row.direction is LevelDirection.BELOW]
    return LevelDistance(
        ok=True,
        name=str(last["name"] or secid),
        secid=secid,
        period=period,
        adjust=adjust,
        as_of=parse_bar_timestamp(last["timestamp"]),
        price=round(ref, 4),
        price_reference=(
            PriceReference.ARGUMENT if price is not None else PriceReference.LAST_CLOSE
        ),
        atr14=_round(atr),
        levels=rows,
        nearest_above=min(above, key=lambda row: row.level) if above else None,
        nearest_below=max(below, key=lambda row: row.level) if below else None,
    )


def compare_frame_performance(
    frames: Mapping[SecID, pl.DataFrame],
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    start: Date | None = None,
    end: Date | None = None,
    bars: int | None = None,
) -> PerformanceComparison:
    """Compare window returns of several instruments and their excess returns."""
    unique = list(frames)
    if not 2 <= len(unique) <= 8:
        raise InvalidInputError("provide between 2 and 8 instruments")

    raw_rows: list[tuple[SecID, str, int, BarTimestamp, BarTimestamp, float, float, float]] = []
    for secid in unique:
        frame = frames[secid]
        selected = _select_window(frame, start, end, bars)
        if selected.height < 2:
            raise InvalidInputError(
                f"{secid}: window has {selected.height} bar(s); need at least 2"
            )
        summary = (
            selected.lazy()
            .select(
                pl.col("name").first().alias("name"),
                pl.col("timestamp").first().alias("start_timestamp"),
                pl.col("timestamp").last().alias("end_timestamp"),
                pl.col("close").first().cast(pl.Float64).alias("start_close"),
                pl.col("close").last().cast(pl.Float64).alias("end_close"),
                (pl.col("close").last() / pl.col("close").first() - 1.0).alias("return_ratio"),
            )
            .collect()
            .row(0, named=True)
        )
        raw_rows.append(
            (
                secid,
                str(summary["name"] or secid),
                selected.height,
                parse_bar_timestamp(summary["start_timestamp"]),
                parse_bar_timestamp(summary["end_timestamp"]),
                parse_float(summary["start_close"]) or 0.0,
                parse_float(summary["end_close"]) or 0.0,
                parse_float(summary["return_ratio"]) or 0.0,
            )
        )

    returns_frame = (
        pl.DataFrame(
            {
                "secid": [str(row[0]) for row in raw_rows],
                "return_ratio": [row[7] for row in raw_rows],
            }
        )
        .lazy()
        .select(
            pl.col("secid"),
            (pl.col("return_ratio") - pl.col("return_ratio").first()).alias("excess"),
            (pl.col("return_ratio").max() - pl.col("return_ratio").min()).alias("spread"),
        )
        .collect()
    )
    excess_by_secid = dict(
        zip(
            returns_frame["secid"].to_list(),
            returns_frame["excess"].to_list(),
            strict=True,
        )
    )
    rows = [
        ComparisonRecord(
            name=name,
            secid=secid,
            num_bars=num_bars,
            start_timestamp=start_timestamp,
            end_timestamp=end_timestamp,
            start_close=_round(start_close),
            end_close=_round(end_close),
            return_ratio=_round(return_ratio, 6),
            excess=_round(parse_float(excess_by_secid[str(secid)]), 6),
        )
        for (
            secid,
            name,
            num_bars,
            start_timestamp,
            end_timestamp,
            start_close,
            end_close,
            return_ratio,
        ) in raw_rows
    ]
    returns = [row[7] for row in raw_rows]
    best_index = max(range(len(raw_rows)), key=lambda index: returns[index])
    worst_index = min(range(len(raw_rows)), key=lambda index: returns[index])
    spread = returns_frame["spread"][0]
    return PerformanceComparison(
        ok=True,
        period=period,
        adjust=adjust,
        benchmark=str(raw_rows[0][0]),
        comparisons=rows,
        best=str(raw_rows[best_index][0]),
        worst=str(raw_rows[worst_index][0]),
        spread=_round(parse_float(spread), 6),
    )
