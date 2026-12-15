"""Wire formatting for K-line series."""

from golden_duckie.astock_data.models import ColumnValue, KlineBar, KlineSeries, KlineShape
from golden_duckie.astock_data.presenters.responses import (
    KlineColumns,
    KlineData,
    KlineRows,
    KlineSeriesView,
)


def _rows_to_columns(rows: list[KlineBar]) -> dict[str, list[ColumnValue]]:
    """Turn typed rows into column arrays for pl.DataFrame(...)."""
    return {
        "timestamp": [row.timestamp for row in rows],
        "open": [row.open for row in rows],
        "high": [row.high for row in rows],
        "low": [row.low for row in rows],
        "close": [row.close for row in rows],
        "volume": [row.volume for row in rows],
        "amount": [row.amount for row in rows],
        "amplitude": [row.amplitude for row in rows],
        "change_ratio": [row.change_ratio for row in rows],
        "change": [row.change for row in rows],
        "turnover_rate": [row.turnover_rate for row in rows],
        "settlement": [row.settlement for row in rows],
    }


def format_kline_series(series: KlineSeries, shape: KlineShape) -> KlineSeriesView:
    """Convert one internal row-based KlineSeries to the requested wire layout."""
    resolved_shape = KlineShape(shape)
    data: KlineData
    if resolved_shape is KlineShape.ROWS:
        data = KlineRows(rows=series.bars)
    else:
        data = KlineColumns(columns=_rows_to_columns(series.bars))
    return KlineSeriesView(
        ok=series.ok,
        secid=series.secid,
        name=series.name,
        period=series.period,
        adjust=series.adjust,
        shape=resolved_shape,
        num_bars=series.num_bars,
        source=series.source,
        estimated_amount=series.estimated_amount,
        has_more=series.has_more,
        data=data,
        metadata=series.metadata,
    )


__all__ = ["format_kline_series"]
