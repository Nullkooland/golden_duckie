"""Regression tests for type-design invariants and runtime guards."""

from dataclasses import dataclass

import pytest

from golden_duckie.astock_data.models import KlineSeries
from golden_duckie.astock_data.models.common import KlineShape
from golden_duckie.astock_data.presenters.kline import format_kline_series
from golden_duckie.astock_data.presenters.responses import KlineColumns as KlineColumnsWire
from golden_duckie.astock_data.presenters.responses import KlineRows as KlineRowsWire
from golden_duckie.core.http import HostThrottle
from golden_duckie.core.types import Adjust, MarketType, Period, SecID
from golden_duckie.core.views import build_view


@dataclass(frozen=True)
class _Source:
    value: int


@dataclass(frozen=True)
class _View(_Source):
    markdown: str = ""


@dataclass(frozen=True)
class _IncompatibleSource:
    other: str


def test_build_view_copies_fields_and_attaches_markdown() -> None:
    view = build_view(_View, _Source(7), markdown="**ok**")
    assert view.value == 7
    assert view.markdown == "**ok**"


def test_build_view_rejects_incompatible_source() -> None:
    with pytest.raises(TypeError, match="fields do not match"):
        build_view(_View, _IncompatibleSource("x"), markdown="x")


def test_kline_series_formats_rows_and_columns_at_presentation() -> None:
    series = KlineSeries(
        ok=True,
        secid=SecID(MarketType.SH, "600000"),
        name=None,
        period=Period.DAILY,
        adjust=Adjust.FORWARD,
        num_bars=0,
        source="test",
        estimated_amount=False,
        has_more=False,
        bars=[],
    )
    rows_view = format_kline_series(series, KlineShape.ROWS)
    assert isinstance(rows_view.data, KlineRowsWire)
    assert rows_view.data.rows == []
    columns_view = format_kline_series(series, KlineShape.COLUMNS)
    assert isinstance(columns_view.data, KlineColumnsWire)
    assert columns_view.data.columns["close"] == []


def test_throttle_snapshot_returns_typed_records() -> None:
    throttle = HostThrottle(min_interval_seconds=0, cooldown_seconds=60, max_num_failures=2)
    throttle.mark_down("example.test")
    throttle.mark_down("example.test")
    snapshot = throttle.snapshot()
    assert len(snapshot) == 1
    assert snapshot[0].host == "example.test"
    assert snapshot[0].num_failures == 2
    assert snapshot[0].cooling_down is True
