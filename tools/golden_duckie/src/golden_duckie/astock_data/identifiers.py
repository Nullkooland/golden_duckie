"""Parsing and canonicalization of explicit EastMoney secids.

The identifier module owns syntax validation and case canonicalization. It
depends only on the static instrument catalog, never on aggregator modules.
"""

import re
from functools import lru_cache

from golden_duckie.astock_data.instrument_catalog import (
    METAL_SPOT,
    OIL_SERIES,
    SNAPSHOT_INSTRUMENTS,
)
from golden_duckie.astock_data.models import Instrument
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.types import MarketType, SecID

_SECID_RE = re.compile(r"^\d{1,3}\.[A-Za-z0-9]+$")
_FUND_SECID_RE = re.compile(r"^150\.(\d{6})$")
_FUND_CODE_RE = re.compile(r"^\d{6}$")


def _registries() -> tuple[tuple[Instrument, ...], ...]:
    return (SNAPSHOT_INSTRUMENTS, METAL_SPOT, OIL_SERIES)


@lru_cache(maxsize=1)
def _secid_index() -> dict[str, SecID]:
    return {
        str(entry.secid).lower(): entry.secid for registry in _registries() for entry in registry
    }


def parse_secid(value: str) -> SecID:
    """Validate an explicit `<market>.<symbol>` secid and canonicalize its case."""
    raw = value.strip()
    if not raw:
        raise InvalidInputError("secid must not be empty.")
    if not _SECID_RE.fullmatch(raw):
        raise InvalidInputError(
            f"invalid secid {value!r}: expected '<market>.<symbol>', e.g. "
            "'1.600519', '0.000001', '1.000300', '90.BK0478' or '118.SHAU'. "
            "Call search_instrument to resolve a name or bare code into a secid."
        )
    market_text, _, symbol = raw.partition(".")
    try:
        market = MarketType(int(market_text))
    except ValueError as exc:
        raise InvalidInputError(
            f"invalid secid {value!r}: unknown market {market_text!r}."
        ) from exc
    canonical = _secid_index().get(raw.lower())
    if canonical is not None:
        return canonical
    if market is MarketType.BOARD:
        return SecID(market, symbol.upper())
    try:
        return SecID(market, symbol)
    except ValueError as exc:
        raise InvalidInputError(f"invalid secid {value!r}: {exc}") from exc


def parse_fund_secid(value: str) -> SecID:
    """Validate and normalize an OTC fund secid string (``150.xxxxxx``)."""
    raw = value.strip()
    match = _FUND_SECID_RE.fullmatch(raw)
    if match is None:
        raise InvalidInputError(
            "fund secid must be 150.xxxxxx, e.g. 150.000961; "
            "call search_instrument to resolve a bare fund code."
        )
    return SecID(MarketType.OTC_FUND, match.group(1))


def ensure_fund_secid(secid: SecID) -> SecID:
    """Validate a parsed SecID as an OTC fund identifier (``150.xxxxxx``)."""
    if secid.market is not MarketType.OTC_FUND or _FUND_CODE_RE.fullmatch(secid.code) is None:
        raise InvalidInputError(
            "fund secid must be 150.xxxxxx, e.g. 150.000961; "
            "call search_instrument to resolve a bare fund code."
        )
    return secid


__all__ = ["ensure_fund_secid", "parse_fund_secid", "parse_secid"]
