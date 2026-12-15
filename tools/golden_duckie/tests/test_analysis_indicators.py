"""Bollinger bandwidth rank fields on the analysis indicator frame."""

from datetime import date as Date
from datetime import timedelta as TimeDelta

import polars as pl

from golden_duckie.astock_analysis.analyze import (
    COLUMNS,
    _latest_snapshot,
    attach_indicators,
)


def _frame(closes: list[float]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "timestamp": [Date(2025, 1, 1) + TimeDelta(days=index) for index in range(len(closes))],
            "close": closes,
            "high": [value * 1.01 for value in closes],
            "low": [value * 0.99 for value in closes],
            "volume": [1000.0] * len(closes),
        }
    )


def test_bandwidth_rank_is_low_when_recent_range_compresses() -> None:
    closes = [10.0 + (index % 5) * 0.5 for index in range(100)] + [
        11.0 + (index % 3) * 5e-2 for index in range(30)
    ]
    frame = attach_indicators(_frame(closes), long_window=120)
    assert "bb_width_rank" in COLUMNS
    snapshot = _latest_snapshot(frame)
    assert snapshot.bb_width is not None
    assert snapshot.bb_width_avg is not None
    rank = snapshot.bb_width_rank
    assert rank is not None
    assert isinstance(rank, float)
    assert 0.0 <= rank <= 100.0
    assert rank < 30.0


def test_bandwidth_rank_window_shortens_with_available_history() -> None:
    closes = [10.0 + (index % 7) * 0.3 for index in range(60)]
    frame = attach_indicators(_frame(closes), long_window=250)
    snapshot = _latest_snapshot(frame)
    assert snapshot.bb_width_rank is not None
    assert snapshot.bb_width_avg is not None
