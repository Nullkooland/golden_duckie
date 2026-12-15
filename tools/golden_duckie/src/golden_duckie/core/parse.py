"""Parsing and Beijing-time helpers shared by the data sources.

Upstream payloads are loosely typed (strings, ``"-"`` placeshareholders, booleans,
NaN), so every conversion is total: junk becomes ``None`` rather than raising.

The A-share market runs on Asia/Shanghai (UTC+8, no DST). ``zoneinfo`` is used
instead of a hand-rolled ``timezone(TimeDelta(hours=8))`` so the intent is on
the record and the value interoperates with tz-aware datetimes from upstream.
"""

import math
import re
from datetime import date as Date
from datetime import datetime as DateTime
from datetime import time as Time
from zoneinfo import ZoneInfo

from golden_duckie.core.types import DATE_PERIODS, BarTimestamp, Period

CN_TZ = ZoneInfo("Asia/Shanghai")

_SOURCE_DATE_PATTERN: re.Pattern[str] = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T].*)?")


def to_cn_time(value: DateTime) -> DateTime:
    """Return a naive datetime in Beijing time (UTC+8)."""
    if value.tzinfo is None:
        return value
    return value.astimezone(CN_TZ).replace(tzinfo=None)


def get_now_cn() -> DateTime:
    """Current Beijing time as a naive datetime (UTC+8)."""
    return DateTime.now(CN_TZ).replace(tzinfo=None)


def get_date_cn() -> Date:
    """Current trading date in Beijing."""
    return get_now_cn().date()


def parse_str(value: object) -> str | None:
    return str(value) if value is not None else None


def parse_float(value: object) -> float | None:
    """Coerce an upstream value to float; ``"-"``, ``""`` and junk become None."""
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, str | int | float):
        return None
    try:
        result = float(value)
    except ValueError:
        return None
    if not math.isfinite(result):
        return None
    return result


def parse_int(value: object) -> int | None:
    number = parse_float(value)
    return None if number is None else int(number)


def parse_rounded_float(value: object, digits: int = 2) -> float | None:
    number = parse_float(value)
    return None if number is None else round(number, digits)


def parse_bar_timestamp(value: object) -> BarTimestamp:
    """Parse a stored/upstream bar timestamp as Beijing date/datetime."""
    if isinstance(value, DateTime):
        return to_cn_time(value)
    if isinstance(value, Date):
        return value
    text = str(value)
    if len(text) == 10:
        return Date.fromisoformat(text)
    return to_cn_time(DateTime.fromisoformat(text))


def normalize_timestamp(value: str, period: Period) -> BarTimestamp:
    """Normalize a provider K-line timestamp to Beijing date/datetime."""
    text = value.strip()
    if period in DATE_PERIODS:
        return Date.fromisoformat(text[:10])
    return to_cn_time(DateTime.fromisoformat(text))


def get_as_of(value: object) -> DateTime | None:
    """Parse a Unix timestamp (seconds) as Beijing datetime."""
    timestamp = parse_float(value)
    if timestamp is None or timestamp <= 0:
        return None
    try:
        return DateTime.fromtimestamp(timestamp, tz=CN_TZ).replace(tzinfo=None)
    except OverflowError, OSError, ValueError:
        return None


def parse_source_date(value: object) -> Date | None:
    """Parse an upstream ``YYYY-MM-DD[ HH:MM:SS]`` value to a date.

    Only the date prefix is used; upstream timestamps are always Beijing time.
    Compact (``YYYYMMDD``) and slash-separated values are rejected here and
    normalized explicitly by the adapter that owns that source.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _SOURCE_DATE_PATTERN.fullmatch(text):
        return None
    try:
        return Date.fromisoformat(text[:10])
    except ValueError:
        return None


def parse_compact_source_date(value: object) -> Date | None:
    """Parse an upstream compact ``YYYYMMDD`` value to a date."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        return None
    if len(text) != 8 or not text.isdigit():
        return None
    try:
        return Date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:]}")
    except ValueError:
        return None


def parse_percent_ratio(value: object, digits: int = 4) -> float | None:
    """Convert an upstream percent-point number (12.34) to a ratio (0.1234)."""
    number = parse_float(value)
    return None if number is None else round(number / 100, digits)


def parse_ratio(value: object, digits: int = 6) -> float | None:
    """Coerce an upstream decimal ratio (0.0123) and round to ``digits``."""
    number = parse_float(value)
    return None if number is None else round(number, digits)


def parse_clock(value: object) -> Time | None:
    """Parse an ``HHMMSS`` integer as a ``time`` (92500 -> 09:25:00)."""
    number = parse_int(value)
    if number is None or number <= 0:
        return None
    try:
        return Time(number // 10000, number // 100 % 100, number % 100)
    except ValueError:
        return None


__all__ = [
    "CN_TZ",
    "get_as_of",
    "get_date_cn",
    "get_now_cn",
    "normalize_timestamp",
    "parse_bar_timestamp",
    "parse_clock",
    "parse_compact_source_date",
    "parse_float",
    "parse_int",
    "parse_percent_ratio",
    "parse_ratio",
    "parse_rounded_float",
    "parse_source_date",
    "parse_str",
    "to_cn_time",
]
