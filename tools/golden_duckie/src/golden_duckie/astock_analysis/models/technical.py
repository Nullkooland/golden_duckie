"""Generated model submodule."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from golden_duckie.core.types import Adjust, BarTimestamp, Period, SecID


class ChartTheme(StrEnum):
    DARK = "dark"
    LIGHT = "light"


class SignalBias(StrEnum):
    """Directional interpretation of a technical signal."""

    BULL = "bull"
    BEAR = "bear"
    NEUTRAL = "neutral"


class LevelDirection(StrEnum):
    """Direction of a price level relative to the reference price."""

    ABOVE = "上方"
    BELOW = "下方"


class PriceReference(StrEnum):
    """Where the reference price for level-distance analysis came from."""

    ARGUMENT = "argument"
    LAST_CLOSE = "last_close"


@dataclass(frozen=True, slots=True)
class IndicatorSnapshot:
    timestamp: BarTimestamp
    close: float | None
    ma5: float | None
    ma10: float | None
    ma20: float | None
    ma60: float | None
    ema12: float | None
    ema26: float | None
    macd: float | None
    macdsignal: float | None
    macdhist: float | None
    rsi14: float | None
    rsi6: float | None
    atr14: float | None
    atr_ratio: float | None
    adx14: float | None
    plus_di: float | None
    minus_di: float | None
    upperband: float | None
    middleband: float | None
    lowerband: float | None
    bb_percent_b: float | None
    bb_width: float | None
    bb_width_rank: float | None
    bb_width_avg: float | None
    slowk: float | None
    slowd: float | None
    mfi14: float | None
    willr14: float | None
    roc10: float | None
    obv: float | None
    supertrend: float | None
    trend: int | None
    vol_ma20: float | None
    vol_ratio: float | None
    high_20: float | None
    low_20: float | None
    high_60: float | None
    low_60: float | None
    high_250: float | None
    low_250: float | None
    ret_1d: float | None
    ret_5d: float | None
    ret_20d: float | None
    ret_60d: float | None
    range_position_250: float | None
    drawdown_60: float | None


@dataclass(frozen=True, slots=True)
class Signal:
    name: str
    value: str
    bias: SignalBias


@dataclass(frozen=True, slots=True)
class RecentBar:
    timestamp: BarTimestamp
    close: float | None
    change_ratio: float | None
    ma5: float | None
    ma20: float | None
    rsi14: float | None
    macdhist: float | None
    vol_ratio: float | None


@dataclass(frozen=True)
class IndicatorAnalysis:
    ok: bool
    name: str
    secid: SecID
    period: Period
    adjust: Adjust
    num_bars: int
    first_timestamp: BarTimestamp
    last_timestamp: BarTimestamp
    snapshot: IndicatorSnapshot
    signals: list[Signal]
    recent: list[RecentBar]
    num_long_window_bars: int = 0


@dataclass(frozen=True)
class ChartOutput:
    ok: bool
    chart: Path
    renderer: str
    name: str
    secid: SecID
    period: Period
    adjust: Adjust
    num_bars: int
    first_timestamp: BarTimestamp
    last_timestamp: BarTimestamp
    num_boll_period_bars: int
    boll_std: float
    volume: bool
    macd: bool
    num_panels: int


@dataclass(frozen=True, slots=True)
class WindowRange:
    num_bars: int
    start_timestamp: BarTimestamp
    end_timestamp: BarTimestamp
    start_close: float | None
    end_close: float | None


@dataclass(frozen=True)
class WindowStats:
    ok: bool
    name: str
    secid: SecID
    period: Period
    adjust: Adjust
    window: WindowRange
    return_ratio: float | None
    high: float | None
    high_timestamp: BarTimestamp
    low: float | None
    low_timestamp: BarTimestamp
    range: float | None
    from_high: float | None
    from_low: float | None
    max_drawdown: float | None
    max_runup: float | None
    bar_std: float | None
    num_up_bars: int
    num_down_bars: int
    num_flat_bars: int
    avg_volume: float | None
    avg_amount: float | None
    total_amount: float | None
    avg_turnover: float | None


@dataclass(frozen=True, slots=True)
class PriceLevel:
    level: float
    direction: LevelDirection
    distance: float | None
    atr_multiple: float | None


@dataclass(frozen=True)
class LevelDistance:
    ok: bool
    name: str
    secid: SecID
    period: Period
    adjust: Adjust
    as_of: BarTimestamp
    price: float
    price_reference: PriceReference
    atr14: float | None
    levels: list[PriceLevel]
    nearest_above: PriceLevel | None
    nearest_below: PriceLevel | None


@dataclass(frozen=True, slots=True)
class ComparisonRecord:
    name: str
    secid: SecID
    num_bars: int
    start_timestamp: BarTimestamp
    end_timestamp: BarTimestamp
    start_close: float | None
    end_close: float | None
    return_ratio: float | None
    excess: float | None


@dataclass(frozen=True)
class PerformanceComparison:
    ok: bool
    period: Period
    adjust: Adjust
    benchmark: str
    comparisons: list[ComparisonRecord]
    best: str
    worst: str
    spread: float | None
