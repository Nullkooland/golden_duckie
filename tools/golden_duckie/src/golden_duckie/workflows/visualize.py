#!/usr/bin/env python
"""Render an interactive chart page from the local K-line store.

Each pane is a wrchart chart config rendered by Lightweight Charts 5 (pinned
CDN): candles + BOLL-M (upper/middle/lower bands), volume with volume MA, and
MACD DIF/DEA/HIST are joined in a single page. The three charts keep their own
y scale and unit while zoom, pan and the crosshair stay in sync through the
Lightweight Charts API.

Indicators come from ``analyze.attach_indicators`` (``polars_talib``), so this
module only renders. The page is standalone but loads the Lightweight Charts
bundle from unpkg, so opening it needs network access.

The palette and page chrome live in ``../assets/chart.css`` and are embedded
into the generated page. Lightweight Charts draws on canvas and cannot read
CSS, so the page resolves ``var(--token)`` values with ``getComputedStyle``
before creating each chart; change colors in the CSS file only.

    .venv/bin/python -m golden_duckie chart 1.601899
    .venv/bin/python -m golden_duckie chart 1.601899 --period weekly --tail 120

Run it with the project venv: it needs polars, polars_talib and wrchart.
"""

import functools
import html
import json
from pathlib import Path

import polars as pl
import wrchart as wrc

from golden_duckie.astock_analysis.analyze import attach_indicators, get_num_year_bars
from golden_duckie.astock_analysis.models import ChartOutput
from golden_duckie.astock_data.kline import load_local_frame
from golden_duckie.core.config import get_settings
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import (
    format_adjust_label,
    format_number,
    format_signed_percent,
)
from golden_duckie.core.parse import parse_bar_timestamp, parse_float
from golden_duckie.core.types import INTRADAY_PERIODS, Adjust, Period, SecID

_BOLL_PERIOD = 20
_BOLL_STD = 2.0

_UP_COLOR = "var(--candle-up)"
_DOWN_COLOR = "var(--candle-down)"
_VOLUME_UP_COLOR = "var(--volume-up)"
_VOLUME_DOWN_COLOR = "var(--volume-down)"
_DIF_COLOR = "var(--macd-dif)"
_DEA_COLOR = "var(--macd-dea)"
_BOLL_UPPER_COLOR = "var(--boll-upper)"
_BOLL_MIDDLE_COLOR = "var(--boll-middle)"
_BOLL_LOWER_COLOR = "var(--boll-lower)"
_VOL_MA_PERIODS = (5, 10, 20)
_VOL_MA_COLORS = [f"var(--vol-ma-{index})" for index in range(1, len(_VOL_MA_PERIODS) + 1)]

_PERIOD_LABELS: dict[Period, str] = {
    Period.DAILY: "日线",
    Period.WEEKLY: "周线",
    Period.MONTHLY: "月线",
    Period.MIN5: "5 分钟",
    Period.MIN15: "15 分钟",
    Period.MIN30: "30 分钟",
    Period.MIN60: "60 分钟",
}

_GAP = 6


def _object_dict(value: object, what: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"unexpected {what} payload: expected object")
    return {str(key): item for key, item in value.items()}


def _json_config(
    chart: wrc.Chart, *, height: int, show_time_axis: bool, period: Period
) -> dict[str, object]:
    config = _object_dict(json.loads(chart.to_json()), "chart config")
    config["width"] = chart.width
    config["height"] = height
    config.pop("title", None)
    options = _object_dict(config.get("options"), "chart options")
    time_scale = _object_dict(options.setdefault("timeScale", {}), "timeScale")
    time_scale["visible"] = show_time_axis
    time_scale["timeVisible"] = period in INTRADAY_PERIODS
    time_scale["secondsVisible"] = False
    time_scale["fixLeftEdge"] = True
    time_scale["fixRightEdge"] = True
    time_scale["rightOffset"] = 0
    time_scale["lockVisibleTimeRangeOnResize"] = True
    right_price_scale = _object_dict(options.setdefault("rightPriceScale", {}), "rightPriceScale")
    right_price_scale["minimumWidth"] = 64
    return config


def _line_frame(view: pl.DataFrame, column: str) -> pl.DataFrame:
    return (
        view.lazy()
        .select("timestamp", pl.col(column).alias("value"))
        .drop_nulls()
        .filter(pl.col("value").is_finite())
        .collect()
    )


_CSS_PATH = Path(__file__).resolve().parent / "assets" / "chart.css"
_PAGE_PATH = Path(__file__).resolve().parent / "assets" / "chart_page.html"


@functools.cache
def _load_css() -> str:
    return _CSS_PATH.read_text(encoding="utf-8")


@functools.cache
def _load_page_template() -> str:
    return _PAGE_PATH.read_text(encoding="utf-8")


def _build_page(
    configs: dict[str, dict[str, object]],
    heights: dict[str, int],
    title: str,
    meta: str,
    *,
    dark: bool,
    width: int,
    time_visible: bool,
) -> str:
    panes = "".join(
        f'<div id="pane-{name}" class="pane" style="height:{heights[name]}px"></div>'
        for name in configs
    )
    values = {
        "@@TITLE@@": html.escape(title),
        "@@META@@": html.escape(meta),
        "@@CSS@@": _load_css(),
        "@@PANES@@": panes,
        "@@THEME@@": "dark" if dark else "light",
        "@@WIDTH@@": str(width),
        "@@CONFIGS_JS@@": json.dumps(configs, ensure_ascii=False, allow_nan=True),
        "@@HEIGHTS_JS@@": json.dumps(heights),
        "@@TIME_VISIBLE@@": str(bool(time_visible)).lower(),
    }
    page = _load_page_template()
    for placeholder, value in values.items():
        page = page.replace(placeholder, value)
    return page


def _pane_heights(height: int, show_volume: bool, show_macd: bool) -> dict[str, int]:
    weights = {"price": 0.62}
    if show_volume:
        weights["volume"] = 0.15
    if show_macd:
        weights["macd"] = 0.23
    total = sum(weights.values())
    available = height - _GAP * (len(weights) - 1)
    heights: dict[str, int] = {}
    for name, weight in weights.items():
        heights[name] = max(60, int(available * weight / total))
    return heights


def _prepare_view(
    secid: SecID,
    period: Period,
    adjust: Adjust,
    tail: int,
    show_volume: bool,
) -> tuple[pl.DataFrame, bool]:
    full = load_local_frame(secid, period, adjust)
    full = attach_indicators(full, get_num_year_bars(period))
    if show_volume:
        missing = [
            ma_period for ma_period in _VOL_MA_PERIODS if f"vol_ma{ma_period}" not in full.columns
        ]
        if missing:
            full = (
                full.lazy()
                .with_columns(
                    [
                        pl.col("volume").rolling_mean(ma_period).alias(f"vol_ma{ma_period}")
                        for ma_period in missing
                    ]
                )
                .collect()
            )
    view = full.tail(tail) if tail else full
    if view.height < 2:
        raise InvalidInputError("not enough bars to draw a chart; sync more history first")
    timestamp_dtype = view.schema["timestamp"]
    if period in INTRADAY_PERIODS and getattr(timestamp_dtype, "time_zone", None) is None:
        view = (
            view.lazy()
            .with_columns(
                pl.col("timestamp")
                .dt.replace_time_zone("Asia/Shanghai")
                .dt.convert_time_zone("UTC")
            )
            .collect()
        )
    volume_max = parse_float(
        view.lazy().select(pl.col("volume").fill_null(0).max()).collect().item()
    )
    if show_volume and (volume_max is None or volume_max <= 0):
        show_volume = False
    return view, show_volume


def _price_config(
    view: pl.DataFrame,
    *,
    width: int,
    height: int,
    dark: bool,
    period: Period,
    show_time_axis: bool,
) -> dict[str, object]:
    price = wrc.Chart(
        width=width,
        height=height,
        theme=wrc.DARK if dark else wrc.LIGHT,
        backend="lightweight",
    )
    price.add_candlestick(
        view.select("timestamp", "open", "high", "low", "close"),
        up_color=_UP_COLOR,
        down_color=_DOWN_COLOR,
        border_up_color=_UP_COLOR,
        border_down_color=_DOWN_COLOR,
        wick_up_color=_UP_COLOR,
        wick_down_color=_DOWN_COLOR,
        price_line_visible=False,
    )
    for column, color, line_title in (
        ("upperband", _BOLL_UPPER_COLOR, "BOLL-U"),
        ("middleband", _BOLL_MIDDLE_COLOR, "BOLL-M"),
        ("lowerband", _BOLL_LOWER_COLOR, "BOLL-L"),
    ):
        price.add_line(
            _line_frame(view, column),
            time_col="timestamp",
            value_col="value",
            color=color,
            line_width=1,
            title=line_title,
            price_line_visible=False,
            last_value_visible=False,
        )
    return _json_config(
        price,
        height=height,
        show_time_axis=show_time_axis,
        period=period,
    )


def _volume_config(
    view: pl.DataFrame,
    *,
    width: int,
    height: int,
    dark: bool,
    period: Period,
    show_time_axis: bool,
) -> dict[str, object]:
    volume_frame = (
        view.lazy()
        .select(
            "timestamp",
            pl.col("volume").alias("value"),
            pl.when(pl.col("close") >= pl.col("open"))
            .then(pl.lit(_VOLUME_UP_COLOR))
            .otherwise(pl.lit(_VOLUME_DOWN_COLOR))
            .alias("color"),
        )
        .collect()
    )
    volume = wrc.Chart(
        width=width,
        height=height,
        theme=wrc.DARK if dark else wrc.LIGHT,
        backend="lightweight",
    )
    volume.add_histogram(
        volume_frame,
        time_col="timestamp",
        value_col="value",
        color_col="color",
        price_line_visible=False,
        last_value_visible=False,
    )
    for period_value, color in zip(_VOL_MA_PERIODS, _VOL_MA_COLORS, strict=False):
        volume.add_line(
            _line_frame(view, f"vol_ma{period_value}"),
            time_col="timestamp",
            value_col="value",
            color=color,
            line_width=1,
            title=f"VOL MA{period_value}",
            price_line_visible=False,
            last_value_visible=False,
        )
    return _json_config(
        volume,
        height=height,
        show_time_axis=show_time_axis,
        period=period,
    )


def _macd_config(
    view: pl.DataFrame,
    *,
    width: int,
    height: int,
    dark: bool,
    period: Period,
) -> dict[str, object]:
    macd = wrc.Chart(
        width=width,
        height=height,
        theme=wrc.DARK if dark else wrc.LIGHT,
        backend="lightweight",
    )
    macd.add_line(
        _line_frame(view, "macd"),
        time_col="timestamp",
        value_col="value",
        color=_DIF_COLOR,
        line_width=1,
        title="DIF",
        price_line_visible=False,
        last_value_visible=False,
    )
    macd.add_line(
        _line_frame(view, "macdsignal"),
        time_col="timestamp",
        value_col="value",
        color=_DEA_COLOR,
        line_width=1,
        title="DEA",
        price_line_visible=False,
        last_value_visible=False,
    )
    hist_frame = (
        view.lazy()
        .select(
            "timestamp",
            pl.col("macdhist").alias("value"),
            pl.when(pl.col("macdhist") >= 0)
            .then(pl.lit(_VOLUME_UP_COLOR))
            .otherwise(pl.lit(_VOLUME_DOWN_COLOR))
            .alias("color"),
        )
        .drop_nulls()
        .filter(pl.col("value").is_finite())
        .collect()
    )
    macd.add_histogram(
        hist_frame,
        time_col="timestamp",
        value_col="value",
        color_col="color",
        title="HIST",
        price_line_visible=False,
        last_value_visible=False,
    )
    return _json_config(macd, height=height, show_time_axis=True, period=period)


def _build_meta(view: pl.DataFrame) -> str:
    last = view.tail(1).to_dicts()[0]
    return (
        f"{view['timestamp'][0].isoformat()} → {view['timestamp'][-1].isoformat()} · "
        f"{view.height} 根 · 最新 {format_number(last['close'])}"
        f"（{format_signed_percent(last['change_ratio'])}）"
    )


def _resolve_output_path(secid: SecID, period: Period, output: Path | None) -> Path:
    if output is not None:
        return output.expanduser()
    return get_settings().charts_root() / f"{secid}-{period}.html"


def render_chart(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    tail: int = 250,
    *,
    width: int = 1280,
    height: int = 780,
    dark: bool = True,
    show_volume: bool = True,
    show_macd: bool = True,
    output: Path | None = None,
) -> ChartOutput:
    """Render a wrchart HTML page (candles + BOLL-M + VOL + MACD)."""
    view, show_volume = _prepare_view(secid, period, adjust, tail, show_volume)
    name = view["name"][0] or secid
    title = f"{name} {secid} · {_PERIOD_LABELS[period]} · {format_adjust_label(secid, adjust)}"
    heights = _pane_heights(height, show_volume, show_macd)
    configs: dict[str, dict[str, object]] = {
        "price": _price_config(
            view,
            width=width,
            height=heights["price"],
            dark=dark,
            period=period,
            show_time_axis=not show_volume and not show_macd,
        )
    }
    if show_volume:
        configs["volume"] = _volume_config(
            view,
            width=width,
            height=heights["volume"],
            dark=dark,
            period=period,
            show_time_axis=not show_macd,
        )
    if show_macd:
        configs["macd"] = _macd_config(
            view, width=width, height=heights["macd"], dark=dark, period=period
        )
    out = _resolve_output_path(secid, period, output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        _build_page(
            configs,
            heights,
            title,
            _build_meta(view),
            dark=dark,
            width=width,
            time_visible=period in INTRADAY_PERIODS,
        ),
        encoding="utf-8",
    )
    return ChartOutput(
        ok=True,
        chart=out,
        renderer="wrchart.Chart",
        name=str(name),
        secid=secid,
        period=period,
        adjust=adjust,
        num_bars=view.height,
        first_timestamp=parse_bar_timestamp(view["timestamp"][0]),
        last_timestamp=parse_bar_timestamp(view["timestamp"][-1]),
        num_boll_period_bars=_BOLL_PERIOD,
        boll_std=_BOLL_STD,
        volume=show_volume,
        macd=show_macd,
        num_panels=len(configs),
    )
