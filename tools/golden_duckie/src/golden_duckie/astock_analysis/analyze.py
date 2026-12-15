#!/usr/bin/env python
"""Technical analysis for one locally stored A-share K-line dataset.

Reads the Parquet store written by the astock_data MCP ``sync_dataset`` tool and
computes TA-Lib indicators through polars_talib, then prints a compact Chinese
markdown report (or JSON).
"""

import math
from dataclasses import dataclass

import polars as pl
import polars_talib as ta

from golden_duckie.astock_analysis.models import (
    IndicatorAnalysis,
    IndicatorSnapshot,
    RecentBar,
    Signal,
    SignalBias,
)
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import format_percent
from golden_duckie.core.parse import parse_bar_timestamp, parse_rounded_float
from golden_duckie.core.types import Adjust, Period, SecID

_CROSS_WINDOW = 3
COLUMNS = [
    "ma5",
    "ma10",
    "ma20",
    "ma60",
    "ema12",
    "ema26",
    "macd",
    "macdsignal",
    "macdhist",
    "rsi14",
    "rsi6",
    "atr14",
    "atr_ratio",
    "adx14",
    "plus_di",
    "minus_di",
    "upperband",
    "middleband",
    "lowerband",
    "bb_percent_b",
    "bb_width",
    "bb_width_rank",
    "bb_width_avg",
    "slowk",
    "slowd",
    "mfi14",
    "willr14",
    "roc10",
    "obv",
    "supertrend",
    "trend",
    "vol_ma20",
    "vol_ratio",
    "high_20",
    "low_20",
    "high_60",
    "low_60",
    "high_250",
    "low_250",
    "ret_1d",
    "ret_5d",
    "ret_20d",
    "ret_60d",
    "range_position_250",
    "drawdown_60",
]


def get_num_year_bars(period: Period) -> int:
    """Approximate number of bars in a year for the given period."""
    if period is Period.DAILY:
        return 250
    if period is Period.WEEKLY:
        return 52
    if period is Period.MONTHLY:
        return 12
    minutes = int(period.removesuffix("min"))
    return int(240 / minutes * 250)


def attach_indicators(frame: pl.DataFrame, long_window: int) -> pl.DataFrame:
    """Attach TA-Lib indicators and derived columns to a sorted K-line frame."""
    close = pl.col("close")
    high = pl.col("high")
    low = pl.col("low")
    volume = pl.col("volume")

    base = (
        frame.lazy()
        .with_columns(
            ta.sma(close, 5).alias("ma5"),
            ta.sma(close, 10).alias("ma10"),
            ta.sma(close, 20).alias("ma20"),
            ta.sma(close, 60).alias("ma60"),
            ta.ema(close, 12).alias("ema12"),
            ta.ema(close, 26).alias("ema26"),
            ta.macd(close, 12, 26, 9).alias("macd"),
            ta.rsi(close, 14).alias("rsi14"),
            ta.rsi(close, 6).alias("rsi6"),
            ta.atr(high, low, close).alias("atr14"),
            ta.bbands(close, 20, 2.0, 2.0).alias("bb"),
            ta.adx(high, low, close, 14).alias("adx14"),
            ta.plus_di(high, low, close, 14).alias("plus_di"),
            ta.minus_di(high, low, close, 14).alias("minus_di"),
            ta.stoch(high, low, close).alias("stoch"),
            ta.mfi(high, low, close, volume, 14).alias("mfi14"),
            ta.willr(high, low, close, 14).alias("willr14"),
            ta.roc(close, 10).alias("roc10"),
            ta.obv(close, volume).alias("obv"),
            ta.supertrend(high, low, close, 10, 3.0).alias("st"),
        )
        .unnest(["macd", "bb", "stoch", "st"])
        .with_columns(
            (pl.col("atr14") / close).alias("atr_ratio"),
            ((close - pl.col("lowerband")) / (pl.col("upperband") - pl.col("lowerband"))).alias(
                "bb_percent_b"
            ),
            ((pl.col("upperband") - pl.col("lowerband")) / pl.col("middleband")).alias("bb_width"),
            volume.rolling_mean(20).alias("vol_ma20"),
            high.rolling_max(20).alias("high_20"),
            low.rolling_min(20).alias("low_20"),
            high.rolling_max(60).alias("high_60"),
            low.rolling_min(60).alias("low_60"),
            high.rolling_max(long_window).alias("high_250"),
            low.rolling_min(long_window).alias("low_250"),
            close.pct_change(1).alias("ret_1d"),
            close.pct_change(5).alias("ret_5d"),
            close.pct_change(20).alias("ret_20d"),
            close.pct_change(60).alias("ret_60d"),
        )
        .collect()
    )

    width = pl.col("bb_width").fill_nan(None)
    valid_width = int(base.lazy().select(width.drop_nulls().len()).collect().item() or 0)
    width_window = max(1, min(long_window, valid_width))
    return (
        base.lazy()
        .with_columns(
            (pl.col("volume") / pl.col("vol_ma20")).alias("vol_ratio"),
            ((close - pl.col("low_250")) / (pl.col("high_250") - pl.col("low_250"))).alias(
                "range_position_250"
            ),
            ((close - pl.col("high_60")) / pl.col("high_60")).alias("drawdown_60"),
            (width.rolling_rank(window_size=width_window, method="min") / width_window).alias(
                "bb_width_rank"
            ),
            width.rolling_mean(window_size=width_window).alias("bb_width_avg"),
        )
        .collect()
    )


@dataclass(frozen=True, slots=True)
class _CrossState:
    golden: bool
    death: bool


def _recent_crosses(frame: pl.DataFrame) -> tuple[_CrossState, _CrossState]:
    """Detect MA5/MA20 and MACD-histogram crosses in one lazy pass."""
    ma_spread = (pl.col("ma5") - pl.col("ma20")).fill_nan(None).fill_null(0.0)
    macd_hist = pl.col("macdhist").fill_nan(None).fill_null(0.0)
    row = (
        frame.lazy()
        .select(
            ma_spread.alias("ma"),
            ma_spread.shift(1).alias("ma_prev"),
            macd_hist.alias("macd"),
            macd_hist.shift(1).alias("macd_prev"),
        )
        .tail(_CROSS_WINDOW)
        .select(
            ((pl.col("ma") > 0) & (pl.col("ma_prev") <= 0))
            .any()
            .fill_null(False)
            .alias("ma_golden"),
            ((pl.col("ma") < 0) & (pl.col("ma_prev") >= 0))
            .any()
            .fill_null(False)
            .alias("ma_death"),
            ((pl.col("macd") > 0) & (pl.col("macd_prev") <= 0))
            .any()
            .fill_null(False)
            .alias("macd_golden"),
            ((pl.col("macd") < 0) & (pl.col("macd_prev") >= 0))
            .any()
            .fill_null(False)
            .alias("macd_death"),
        )
        .collect()
        .row(0, named=True)
    )
    return (
        _CrossState(golden=bool(row["ma_golden"]), death=bool(row["ma_death"])),
        _CrossState(golden=bool(row["macd_golden"]), death=bool(row["macd_death"])),
    )


def _build_signals(frame: pl.DataFrame, long_window: int) -> list[Signal]:
    last = frame.tail(1).to_dicts()[0]
    close = last["close"]

    signals: list[Signal] = []

    def add(name: str, value: str, bias: SignalBias) -> None:
        signals.append(Signal(name=name, value=value, bias=bias))

    ma20 = last["ma20"]
    ma60 = last["ma60"]
    if close > ma20 > ma60:
        add("均线结构", "多头排列（价 > MA20 > MA60）", SignalBias.BULL)
    elif close < ma20 < ma60:
        add("均线结构", "空头排列（价 < MA20 < MA60）", SignalBias.BEAR)
    else:
        add("均线结构", "均线纠缠，趋势不明", SignalBias.NEUTRAL)

    ma_cross, macd_cross = _recent_crosses(frame)
    if ma_cross.golden:
        add("MA5/MA20", "近 3 根内金叉", SignalBias.BULL)
    elif ma_cross.death:
        add("MA5/MA20", "近 3 根内死叉", SignalBias.BEAR)
    else:
        add("MA5/MA20", "无新交叉", SignalBias.NEUTRAL)

    if macd_cross.golden:
        add("MACD", "柱线由负转正（金叉）", SignalBias.BULL)
    elif macd_cross.death:
        add("MACD", "柱线由正转负（死叉）", SignalBias.BEAR)
    else:
        add("MACD", "柱线方向延续", SignalBias.NEUTRAL)

    rsi = last["rsi14"]
    if rsi is None or math.isnan(rsi):
        add("RSI14", "数据不足", SignalBias.NEUTRAL)
    elif rsi >= 70:
        add("RSI14", f"{rsi:.1f} 超买", SignalBias.BEAR)
    elif rsi <= 30:
        add("RSI14", f"{rsi:.1f} 超卖", SignalBias.BULL)
    else:
        add("RSI14", f"{rsi:.1f} 中性", SignalBias.NEUTRAL)

    percent_b = last["bb_percent_b"]
    if percent_b is not None and not math.isnan(percent_b):
        if percent_b > 1:
            add("布林位置", f"%B {format_percent(percent_b, 0)}，突破上轨", SignalBias.BEAR)
        elif percent_b < 0:
            add("布林位置", f"%B {format_percent(percent_b, 0)}，跌破下轨", SignalBias.BULL)
        else:
            add("布林位置", f"%B {format_percent(percent_b, 0)}", SignalBias.NEUTRAL)

    width = last["bb_width"]
    rank = last["bb_width_rank"]
    if width is not None and not math.isnan(width) and rank is not None and not math.isnan(rank):
        state = "压缩（Squeeze）" if rank <= 0.2 else ("张开" if rank >= 0.8 else "中性")
        add(
            "布林带宽",
            f"{format_percent(width)}，近 {long_window} 根 {format_percent(rank, 0)} 分位，{state}",
            SignalBias.NEUTRAL,
        )

    adx = last["adx14"]
    if adx is not None and not math.isnan(adx):
        direction = "上行" if last["plus_di"] > last["minus_di"] else "下行"
        strength = "趋势较强" if adx >= 25 else "趋势偏弱"
        add("ADX14", f"{adx:.1f}，{strength}（{direction}）", SignalBias.NEUTRAL)

    trend = last["trend"]
    if trend == 1:
        add("SuperTrend", "多头（价格在轨道上方）", SignalBias.BULL)
    elif trend == -1:
        add("SuperTrend", "空头（价格在轨道下方）", SignalBias.BEAR)

    ratio = last["vol_ratio"]
    if ratio is not None and not math.isnan(ratio):
        if ratio >= 1.5:
            add("量能", f"{ratio:.2f}× 20 日均量，放量", SignalBias.BULL)
        elif ratio <= 0.7:
            add("量能", f"{ratio:.2f}× 20 日均量，缩量", SignalBias.NEUTRAL)
        else:
            add("量能", f"{ratio:.2f}× 20 日均量", SignalBias.NEUTRAL)

    price_position = last["range_position_250"]
    if price_position is not None and not math.isnan(price_position):
        add(
            f"{long_window} 根区间位置",
            f"{format_percent(price_position, 0)}"
            f"（高 {last['high_250']:.2f} / 低 {last['low_250']:.2f}）",
            SignalBias.NEUTRAL,
        )

    return signals


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(value)
    return None


def _latest_snapshot(frame: pl.DataFrame) -> IndicatorSnapshot:
    row = frame.tail(1).to_dicts()[0]
    return IndicatorSnapshot(
        timestamp=parse_bar_timestamp(row["timestamp"]),
        close=parse_rounded_float(row.get("close"), 4),
        ma5=parse_rounded_float(row.get("ma5"), 4),
        ma10=parse_rounded_float(row.get("ma10"), 4),
        ma20=parse_rounded_float(row.get("ma20"), 4),
        ma60=parse_rounded_float(row.get("ma60"), 4),
        ema12=parse_rounded_float(row.get("ema12"), 4),
        ema26=parse_rounded_float(row.get("ema26"), 4),
        macd=parse_rounded_float(row.get("macd"), 4),
        macdsignal=parse_rounded_float(row.get("macdsignal"), 4),
        macdhist=parse_rounded_float(row.get("macdhist"), 4),
        rsi14=parse_rounded_float(row.get("rsi14"), 4),
        rsi6=parse_rounded_float(row.get("rsi6"), 4),
        atr14=parse_rounded_float(row.get("atr14"), 4),
        atr_ratio=parse_rounded_float(row.get("atr_ratio"), 4),
        adx14=parse_rounded_float(row.get("adx14"), 4),
        plus_di=parse_rounded_float(row.get("plus_di"), 4),
        minus_di=parse_rounded_float(row.get("minus_di"), 4),
        upperband=parse_rounded_float(row.get("upperband"), 4),
        middleband=parse_rounded_float(row.get("middleband"), 4),
        lowerband=parse_rounded_float(row.get("lowerband"), 4),
        bb_percent_b=parse_rounded_float(row.get("bb_percent_b"), 4),
        bb_width=parse_rounded_float(row.get("bb_width"), 4),
        bb_width_rank=parse_rounded_float(row.get("bb_width_rank"), 4),
        bb_width_avg=parse_rounded_float(row.get("bb_width_avg"), 4),
        slowk=parse_rounded_float(row.get("slowk"), 4),
        slowd=parse_rounded_float(row.get("slowd"), 4),
        mfi14=parse_rounded_float(row.get("mfi14"), 4),
        willr14=parse_rounded_float(row.get("willr14"), 4),
        roc10=parse_rounded_float(row.get("roc10"), 4),
        obv=parse_rounded_float(row.get("obv"), 4),
        supertrend=parse_rounded_float(row.get("supertrend"), 4),
        vol_ma20=parse_rounded_float(row.get("vol_ma20"), 4),
        vol_ratio=parse_rounded_float(row.get("vol_ratio"), 4),
        high_20=parse_rounded_float(row.get("high_20"), 4),
        low_20=parse_rounded_float(row.get("low_20"), 4),
        high_60=parse_rounded_float(row.get("high_60"), 4),
        low_60=parse_rounded_float(row.get("low_60"), 4),
        high_250=parse_rounded_float(row.get("high_250"), 4),
        low_250=parse_rounded_float(row.get("low_250"), 4),
        ret_1d=parse_rounded_float(row.get("ret_1d"), 4),
        ret_5d=parse_rounded_float(row.get("ret_5d"), 4),
        ret_20d=parse_rounded_float(row.get("ret_20d"), 4),
        ret_60d=parse_rounded_float(row.get("ret_60d"), 4),
        range_position_250=parse_rounded_float(row.get("range_position_250"), 4),
        drawdown_60=parse_rounded_float(row.get("drawdown_60"), 4),
        trend=_optional_int(row.get("trend")),
    )


def _recent_rows(frame: pl.DataFrame, num_bars: int = 10) -> list[RecentBar]:
    """Return the last few bars with the indicator columns a report needs."""
    return [
        RecentBar(
            timestamp=parse_bar_timestamp(row["timestamp"]),
            close=parse_rounded_float(row.get("close"), 4),
            change_ratio=parse_rounded_float(row.get("change_ratio"), 4),
            ma5=parse_rounded_float(row.get("ma5"), 4),
            ma20=parse_rounded_float(row.get("ma20"), 4),
            rsi14=parse_rounded_float(row.get("rsi14"), 4),
            macdhist=parse_rounded_float(row.get("macdhist"), 4),
            vol_ratio=parse_rounded_float(row.get("vol_ratio"), 4),
        )
        for row in frame.tail(num_bars).to_dicts()
    ]


def analyze_frame(
    frame: pl.DataFrame,
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    tail: int = 0,
) -> IndicatorAnalysis:
    """Compute indicators, signals and a typed report from an in-memory frame."""
    if tail:
        frame = frame.tail(tail)
    if frame.height < 60:
        raise InvalidInputError(
            f"need at least 60 bars for reliable indicators, got {frame.height}"
        )

    num_long_window_bars = min(get_num_year_bars(period), frame.height)
    frame = attach_indicators(frame, num_long_window_bars)
    snapshot = _latest_snapshot(frame)
    signals = _build_signals(frame, num_long_window_bars)
    first_timestamp = parse_bar_timestamp(frame["timestamp"][0])
    last_timestamp = parse_bar_timestamp(frame["timestamp"][-1])
    name = str(frame["name"][0] or secid)
    return IndicatorAnalysis(
        ok=True,
        name=name,
        secid=secid,
        period=period,
        adjust=adjust,
        num_bars=frame.height,
        first_timestamp=first_timestamp,
        last_timestamp=last_timestamp,
        snapshot=snapshot,
        signals=signals,
        recent=_recent_rows(frame),
        num_long_window_bars=num_long_window_bars,
    )
