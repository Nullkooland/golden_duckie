"""Market-implied ERP proxy tests (pure Polars function)."""

from datetime import date as Date

import pytest

from golden_duckie.astock_analysis.market_erp import build_implied_erp_frame
from golden_duckie.astock_data.models import IndexPePoint, TreasuryYieldPoint


def test_build_implied_erp_series_computes_yields_and_spread() -> None:
    d1 = Date(2026, 12, 22)
    d2 = Date(2026, 12, 23)
    frame = build_implied_erp_frame(
        [
            IndexPePoint(date=d1, pe_ttm=12.0, close=4000.0),
            IndexPePoint(date=d2, pe_ttm=15.0, close=4050.0),
        ],
        [TreasuryYieldPoint(date=d1, y10=1.5e-2), TreasuryYieldPoint(date=d2, y10=1.6e-2)],
        configured_erp=5.1e-2,
    )
    rows = frame.to_dicts()
    assert len(rows) == 2
    assert rows[0]["earnings_yield"] == pytest.approx(8.3333e-2, abs=1e-6)
    assert rows[0]["implied_erp"] == pytest.approx(6.8333e-2, abs=1e-6)
    assert rows[0]["spread_vs_configured"] == pytest.approx(1.7333e-2, abs=1e-6)
    assert rows[1]["earnings_yield"] == pytest.approx(6.6667e-2, abs=1e-6)
    assert rows[1]["implied_erp"] == pytest.approx(5.0667e-2, abs=1e-6)
    assert rows[1]["spread_vs_configured"] == pytest.approx(-3.33e-4, abs=1e-6)


def test_build_implied_erp_series_handles_missing_and_nonpositive_pe() -> None:
    d1 = Date(2026, 12, 22)
    d2 = Date(2026, 12, 23)
    d3 = Date(2026, 12, 24)
    frame = build_implied_erp_frame(
        [
            IndexPePoint(date=d1, pe_ttm=None, close=4000.0),
            IndexPePoint(date=d2, pe_ttm=0.0, close=4000.0),
            IndexPePoint(date=d3, pe_ttm=10.0, close=4000.0),
        ],
        [TreasuryYieldPoint(date=d1, y10=1.5e-2)],
        configured_erp=5.1e-2,
    )
    rows = frame.to_dicts()
    assert rows[0]["earnings_yield"] is None
    assert rows[1]["earnings_yield"] is None
    assert rows[2]["earnings_yield"] == pytest.approx(0.10)
    assert rows[2]["implied_erp"] == pytest.approx(8.5e-2)
    assert rows[2]["spread_vs_configured"] == pytest.approx(3.4e-2)
    empty = build_implied_erp_frame([], [], configured_erp=5.1e-2)
    assert empty.is_empty()
    assert empty.columns == [
        "date",
        "pe_ttm",
        "earnings_yield",
        "cn10y",
        "implied_erp",
        "spread_vs_configured",
    ]
