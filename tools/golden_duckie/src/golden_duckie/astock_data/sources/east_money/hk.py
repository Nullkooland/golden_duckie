"""Hong Kong F10 valuation and fundamentals via the datacenter API."""

from __future__ import annotations

from golden_duckie.astock_data.models import HKValuation
from golden_duckie.core.errors import InvalidInputError, SourcePayloadError
from golden_duckie.core.parse import (
    parse_float,
    parse_int,
    parse_percent_ratio,
    parse_rounded_float,
    parse_source_date,
    parse_str,
)
from golden_duckie.core.types import MarketType, SecID

from . import transport

_HK_VALUATION_REPORT = "RPT_HKF10_FN_MAININDICATOR"


def _hk_secucode(secid: SecID) -> str:
    if secid.market is not MarketType.HK_STOCK:
        raise InvalidInputError(f"{secid} is not a Hong Kong stock secid (expected 116.xxxxx).")
    code = secid.code.zfill(5)
    return f"{code}.HK"


async def fetch_hk_valuation(secid: SecID) -> HKValuation:
    """Latest Hong Kong F10 main-indicator row (PE/PB/market cap in HKD)."""
    secucode = _hk_secucode(secid)
    rows = await transport._get_datacenter(
        _HK_VALUATION_REPORT,
        filter_expr=f'(SECUCODE="{secucode}")',
        sort=("REPORT_DATE", "-1"),
        limit=1,
    )
    if not rows:
        raise SourcePayloadError(f"no Hong Kong F10 main indicators for {secid}.")
    row = rows[0]
    return HKValuation(
        report_date=parse_source_date(row.get("REPORT_DATE")),
        report_type=parse_str(row.get("REPORT_TYPE")),
        pe_ttm=parse_rounded_float(row.get("PE_TTM"), 2),
        pb_ttm=parse_rounded_float(row.get("PB_TTM"), 4),
        eps_ttm=parse_rounded_float(row.get("EPS_TTM"), 4),
        bps=parse_rounded_float(row.get("BPS"), 4),
        total_market_cap_hkd=parse_float(row.get("TOTAL_MARKET_CAP")),
        h_market_cap_hkd=parse_float(row.get("HKSK_MARKET_CAP")),
        total_shares=parse_int(row.get("ISSUED_COMMON_SHARES")),
        h_shares=parse_int(row.get("HK_COMMON_SHARES")),
        dividend_yield=parse_percent_ratio(row.get("DIVIDEND_RATE")),
        currency=parse_str(row.get("CURRENCY")),
    )


__all__ = ["fetch_hk_valuation"]
