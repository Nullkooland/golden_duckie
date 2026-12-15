"""Boundary payload types returned by upstream source adapters.

This module contains data shapes only. Provider-specific parsing belongs in the
source adapter, while shared timestamp normalization lives in ``core.parse``.
``KlinePayload`` stays a mapping-shaped ``TypedDict`` because every K-line
adapter assembles the same response dictionary directly; ``QuotePayload`` is a
dataclass because quote adapters construct it incrementally with optional
order-book levels.
"""

from dataclasses import dataclass
from datetime import datetime as DateTime
from typing import TypedDict

from golden_duckie.astock_data.models import KlineBar, QuoteLevel


class KlinePayload(TypedDict):
    """The normalized payload every K-line adapter returns."""

    symbol_code: str | None
    name: str | None
    bars: list[KlineBar]
    source: str
    estimated_amount: bool


@dataclass(frozen=True, slots=True)
class QuotePayload:
    """The normalized quote payload every quote adapter returns."""

    symbol_code: str | None
    name: str | None
    price: float | None
    change: float | None
    change_ratio: float | None
    open: float | None
    high: float | None
    low: float | None
    prev_close: float | None
    limit_up: float | None
    limit_down: float | None
    avg_price: float | None
    volume_lots: int | None
    amount: float | None
    turnover_rate: float | None
    amplitude: float | None
    volume_ratio: float | None
    pe: float | None
    pe_ttm: float | None
    pb: float | None
    total_market_cap: float | None
    float_market_cap: float | None
    as_of: DateTime | None
    source: str
    bid_levels: list[QuoteLevel] | None = None
    ask_levels: list[QuoteLevel] | None = None


__all__ = ["KlinePayload", "QuotePayload"]
