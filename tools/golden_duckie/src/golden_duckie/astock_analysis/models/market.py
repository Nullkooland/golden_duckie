"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date


@dataclass(frozen=True, slots=True)
class ImpliedERPPoint:
    """One daily implied-ERP observation."""

    date: Date
    pe_ttm: float | None
    earnings_yield: float | None
    cn10y: float | None
    implied_erp: float | None


@dataclass(frozen=True)
class ImpliedERP:
    """Market-implied ERP proxy: index earnings yield minus CN 10Y yield."""

    ok: bool
    index_code: str
    index_name: str | None
    as_of: Date | None
    pe_ttm: float | None
    earnings_yield: float | None
    cn10y: float | None
    cn10y_date: Date | None
    implied_erp: float | None
    configured_erp: float
    configured_erp_as_of: Date
    spread_vs_configured: float | None
    warnings: list[str]
    history: list[ImpliedERPPoint] | None = None
