"""Workflow layer for pure technical analysis over astock_data inputs."""

import asyncio
from collections.abc import Callable, Sequence
from datetime import date as Date

import polars as pl

from golden_duckie.astock_analysis import analyze, metrics
from golden_duckie.astock_analysis.presenters.analyze import render_indicator_analysis
from golden_duckie.astock_analysis.presenters.metrics import (
    render_level_distance,
    render_performance_comparison,
    render_window_stats,
)
from golden_duckie.astock_analysis.presenters.responses import (
    IndicatorAnalysisView,
    LevelDistanceView,
    PerformanceComparisonView,
    WindowStatsView,
)
from golden_duckie.astock_data.kline import load_local_frame
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.types import Adjust, Period, SecID
from golden_duckie.core.views import build_view


def _compute_view[ResultT, ViewT](
    view_type: type[ViewT],
    compute: Callable[..., ResultT],
    render: Callable[[ResultT], str],
    *args: object,
) -> ViewT:
    result = compute(*args)
    return build_view(view_type, result, markdown=render(result))


async def analyze_indicators(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    tail: int = 0,
) -> IndicatorAnalysisView:
    frame = await asyncio.to_thread(load_local_frame, secid, period, adjust)
    return await asyncio.to_thread(
        _compute_view,
        IndicatorAnalysisView,
        analyze.analyze_frame,
        render_indicator_analysis,
        frame,
        secid,
        period,
        adjust,
        tail,
    )


async def get_kline_window_stats(
    secid: SecID,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    start: Date | None = None,
    end: Date | None = None,
    bars: int | None = None,
) -> WindowStatsView:
    frame = await asyncio.to_thread(load_local_frame, secid, period, adjust)
    return await asyncio.to_thread(
        _compute_view,
        WindowStatsView,
        metrics.compute_window_stats,
        render_window_stats,
        frame,
        secid,
        period,
        adjust,
        start,
        end,
        bars,
    )


async def get_price_level_distance(
    secid: SecID,
    levels: Sequence[float],
    price: float | None = None,
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
) -> LevelDistanceView:
    frame = await asyncio.to_thread(load_local_frame, secid, period, adjust)
    return await asyncio.to_thread(
        _compute_view,
        LevelDistanceView,
        metrics.compute_price_level_distance,
        render_level_distance,
        frame,
        secid,
        levels,
        price,
        period,
        adjust,
    )


async def compare_relative_performance(
    secids: list[SecID],
    period: Period = Period.DAILY,
    adjust: Adjust = Adjust.FORWARD,
    start: Date | None = None,
    end: Date | None = None,
    bars: int | None = None,
) -> PerformanceComparisonView:
    unique = list(dict.fromkeys(secids))

    async def load_one(secid: SecID) -> tuple[SecID, pl.DataFrame]:
        frame = await asyncio.to_thread(load_local_frame, secid, period, adjust)
        return secid, frame

    try:
        async with asyncio.TaskGroup() as task_group:
            tasks = [task_group.create_task(load_one(secid)) for secid in unique]
    except* Exception as error_group:
        raise_first_exception(error_group)
    frames: dict[SecID, pl.DataFrame] = dict(task.result() for task in tasks)
    return await asyncio.to_thread(
        _compute_view,
        PerformanceComparisonView,
        metrics.compare_frame_performance,
        render_performance_comparison,
        frames,
        period,
        adjust,
        start,
        end,
        bars,
    )


__all__ = [
    "analyze_indicators",
    "compare_relative_performance",
    "get_kline_window_stats",
    "get_price_level_distance",
]
