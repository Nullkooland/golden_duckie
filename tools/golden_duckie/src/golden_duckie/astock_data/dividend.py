"""Domain helper for dividend implementation status."""

from __future__ import annotations

from datetime import date as Date

from golden_duckie.astock_data.models.common import DividendStatus


def classify_dividend_status(
    progress: str | None,
    ex_dividend_date: Date | None,
) -> DividendStatus:
    """Map disclosure progress and ex-date presence to a stable status code."""
    if ex_dividend_date is not None or (progress is not None and "实施" in progress):
        return DividendStatus.IMPLEMENTED
    if progress is not None and ("股东大会" in progress or "通过" in progress):
        return DividendStatus.APPROVED_NOT_IMPLEMENTED
    if progress is not None and ("董事会" in progress or "预案" in progress):
        return DividendStatus.PROPOSED
    return DividendStatus.UNKNOWN


__all__ = ["classify_dividend_status"]
