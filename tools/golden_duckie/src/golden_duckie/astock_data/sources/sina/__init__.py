"""Sina provider adapter package."""

from . import financials, kline, quotes
from .common import FUTURES_SOURCE_NAME, SOURCE_KEY, SOURCE_NAME
from .financials import (
    fetch_balance_detail,
    fetch_financial_report,
)
from .kline import fetch_futures_kline, fetch_kline
from .quotes import (
    build_futures_quote,
    fetch_futures_quote,
    fetch_hkd_cny_rate,
    fetch_quote,
    format_secid_symbol,
)

__all__ = [
    "FUTURES_SOURCE_NAME",
    "SOURCE_KEY",
    "SOURCE_NAME",
    "build_futures_quote",
    "fetch_balance_detail",
    "fetch_financial_report",
    "fetch_futures_kline",
    "fetch_futures_quote",
    "fetch_hkd_cny_rate",
    "fetch_kline",
    "fetch_quote",
    "financials",
    "format_secid_symbol",
    "kline",
    "quotes",
]
