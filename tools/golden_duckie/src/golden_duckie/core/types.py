"""Datatypes shared by the data, analysis and portfolio layers.

``Period`` and ``Adjust`` used to be duplicated in three ``models.py`` files;
they live here so a K-line request means exactly one thing everywhere.
"""

import re
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime
from enum import IntEnum, StrEnum
from typing import override

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema

BarTimestamp = Date | DateTime
"""A bar timestamp: a date for daily/weekly/monthly bars, a datetime intraday."""


class MarketType(IntEnum):
    """EastMoney market prefix; values match the upstream ``secid`` API."""

    SZ = 0
    SH = 1
    CSI = 2
    BOARD = 90
    GLOBAL_INDEX = 100
    NYMEX = 102
    NASDAQ = 105
    NYSE = 106
    AMEX = 107
    ICE = 112
    SHFE = 113
    DCE = 114
    HK_STOCK = 116
    SGE = 118
    FX_FIXING = 120
    GLOBAL_SPOT = 122
    HK_LONDON = 123
    HK_INDEX = 124
    INE = 142
    OTC_FUND = 150
    CNAL_SPOT = 157
    US_TREASURY = 171
    US_INDEX = 251

    @override
    def __str__(self) -> str:
        return str(int(self))


_SECID_PART_RE: re.Pattern[str] = re.compile(r"^[A-Za-z0-9]+$")
_STOCK_CODE_RE: re.Pattern[str] = re.compile(r"^\d{6}$")


def _require_market_type(value: object) -> MarketType:
    if not isinstance(value, MarketType):
        raise TypeError(f"market must be MarketType, got {type(value).__name__}")
    return value


@dataclass(frozen=True, order=True)
class SecID:
    """Validated EastMoney instrument identifier: numeric market plus code."""

    market: MarketType
    code: str

    def __post_init__(self) -> None:
        _require_market_type(self.market)
        if not self.code or _SECID_PART_RE.fullmatch(self.code) is None:
            raise ValueError(f"invalid secid code: {self.code!r}")

    @override
    def __str__(self) -> str:
        return f"{int(self.market)}.{self.code}"

    @property
    def is_board(self) -> bool:
        """Whether this is an EastMoney board secid (90.BKxxxx)."""
        return self.market is MarketType.BOARD

    def to_stock_code(self) -> str:
        """Return the 6-digit symbol of a validated A-share stock secid."""
        from golden_duckie.core.errors import InvalidInputError

        if self.market not in (MarketType.SZ, MarketType.SH) or not _STOCK_CODE_RE.fullmatch(
            self.code
        ):
            raise InvalidInputError(
                f"{self} is not an A-share stock secid (expected 0.xxxxxx or "
                "1.xxxxxx); quote and K-line tools also accept instrument secids "
                "such as 122.XAU."
            )
        return self.code

    @classmethod
    def __get_pydantic_core_schema__(
        cls,
        _source_type: object,
        _handler: GetCoreSchemaHandler,
    ) -> CoreSchema:
        """Expose the internal type as an EastMoney string at Pydantic boundaries."""
        from pydantic_core import core_schema

        def validate(value: object) -> SecID:
            if isinstance(value, cls):
                return value
            if isinstance(value, str):
                from golden_duckie.astock_data.identifiers import parse_secid

                return parse_secid(value)
            raise ValueError("secid must be a string like '<market>.<code>'")

        return core_schema.no_info_plain_validator_function(
            validate,
            json_schema_input_schema=core_schema.str_schema(max_length=24),
            serialization=core_schema.plain_serializer_function_ser_schema(
                str, return_schema=core_schema.str_schema()
            ),
        )


class Period(StrEnum):
    """K-line period."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    MIN5 = "5min"
    MIN15 = "15min"
    MIN30 = "30min"
    MIN60 = "60min"


class Adjust(StrEnum):
    """Price adjustment applied to a K-line series."""

    NONE = "none"
    FORWARD = "forward"
    BACKWARD = "backward"


DATE_PERIODS: frozenset[Period] = frozenset([Period.DAILY, Period.WEEKLY, Period.MONTHLY])
INTRADAY_PERIODS: frozenset[Period] = frozenset(
    [Period.MIN5, Period.MIN15, Period.MIN30, Period.MIN60]
)
"""Periods whose bars carry a time-of-day timestamp."""


__all__ = [
    "DATE_PERIODS",
    "INTRADAY_PERIODS",
    "Adjust",
    "BarTimestamp",
    "MarketType",
    "Period",
    "SecID",
]
