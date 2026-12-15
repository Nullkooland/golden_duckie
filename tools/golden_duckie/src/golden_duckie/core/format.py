"""Display formatting helpers shared across analysis and portfolio modules.

Parse/convert upstream values with :mod:`golden_duckie.core.parse` or
:mod:`golden_duckie.core.rounding` first, then render user-facing text here.
No network, file IO or domain-model mutation happens in this module.
"""

import math
from datetime import date as Date
from datetime import datetime as DateTime

from golden_duckie.core.parse import CN_TZ, parse_float
from golden_duckie.core.rounding import round_to
from golden_duckie.core.types import DATE_PERIODS, Adjust, MarketType, Period, SecID

_ADJUST_LABELS: dict[Adjust, str] = {
    Adjust.FORWARD: "前复权",
    Adjust.BACKWARD: "后复权",
    Adjust.NONE: "不复权",
}
_NO_ADJUST_MARKETS: frozenset[MarketType] = frozenset(
    [
        MarketType.NYMEX,
        MarketType.ICE,
        MarketType.SHFE,
        MarketType.DCE,
        MarketType.SGE,
        MarketType.GLOBAL_SPOT,
        MarketType.HK_LONDON,
        MarketType.INE,
        MarketType.CNAL_SPOT,
    ]
)
_NO_ADJUST_INDEX_MARKETS: frozenset[MarketType] = frozenset(
    [MarketType.CSI, MarketType.GLOBAL_INDEX, MarketType.HK_INDEX, MarketType.US_INDEX]
)
_MISSING_PLACEHOLDER = "—"


def format_adjust_label(secid: SecID, adjust: Adjust) -> str:
    """Report label for the price adjustment actually requested.

    A-share secids (0./1.) and cross-market secids (2./100./116./124./251.) use
    the requested adjustment. Futures and spot series have no corporate-action
    adjustment, so label them explicitly instead of pretending ``fqt=1`` means
    前复权.
    """
    market = secid.market
    if market in _NO_ADJUST_MARKETS:
        return "不复权（期货/现货无复权）"
    if market in _NO_ADJUST_INDEX_MARKETS:
        return "不复权（指数无复权）"
    return _ADJUST_LABELS.get(Adjust(adjust), str(adjust))


def format_code(value: object) -> str:
    """Render an identifier, API name, or security code as Markdown inline code."""
    return _MISSING_PLACEHOLDER if value is None else f"`{value}`"


def format_money(value: object, digits: int = 2) -> str:
    """Render a CNY amount as 亿 / 万 / plain 元."""
    number = parse_float(value)
    if number is None:
        return _MISSING_PLACEHOLDER
    if abs(number) >= 1e8:
        return f"{number / 1e8:,.{digits}f} 亿元"
    if abs(number) >= 1e4:
        return f"{number / 1e4:,.{digits}f} 万元"
    return f"{number:,.{digits}f} 元"


def format_shares(value: object) -> str:
    """Render a share count as 亿股 / 万股 / plain 股."""
    number = parse_float(value)
    if number is None:
        return _MISSING_PLACEHOLDER
    if abs(number) >= 1e8:
        return f"{number / 1e8:,.2f} 亿股"
    if abs(number) >= 1e4:
        return f"{number / 1e4:,.2f} 万股"
    return f"{number:,.0f} 股"


def format_text(value: object) -> str:
    """Render any value as text; dates as ISO, missing -> placeholder."""
    if value is None:
        return _MISSING_PLACEHOLDER
    if isinstance(value, (Date, DateTime)):
        return value.isoformat()
    return str(value)


def format_number(value: object, digits: int = 2) -> str:
    """Format a chart/frame or provider value; missing/non-finite -> placeholder."""
    if value is None:
        return _MISSING_PLACEHOLDER
    if isinstance(value, float):
        if not math.isfinite(value):
            return _MISSING_PLACEHOLDER
        return f"{value:,.{digits}f}"
    if isinstance(value, (Date, DateTime)):
        return value.isoformat()
    return str(value)


def format_grouped_number(value: float | None, digits: int = 2) -> str:
    """Format a portfolio number with thousands separators; ``None`` -> ``—``."""
    if value is None:
        return _MISSING_PLACEHOLDER
    return f"{value:,.{digits}f}"


def format_percent(value: float | None, digits: int = 2) -> str:
    """Format a decimal ratio as a percentage (``0.234`` -> ``23.40%``)."""
    if value is None:
        return _MISSING_PLACEHOLDER
    return f"{round_to(value * 100, digits):.{digits}f}%"


def format_signed_percent(value: float | None, digits: int = 2) -> str:
    """Format a decimal ratio as a signed percentage (``0.123`` -> ``+12.30%``)."""
    if value is None:
        return _MISSING_PLACEHOLDER
    return f"{round_to(value * 100, digits):+.{digits}f}%"


def format_ratio(value: float | None, digits: int = 2) -> str:
    """Format a unitless ratio without a percent sign."""
    if value is None:
        return _MISSING_PLACEHOLDER
    return f"{value:.{digits}f}"


def format_multiple(value: float | None, digits: int = 2) -> str:
    """Format a multiple (``12.340`` -> ``12.34 倍``)."""
    if value is None:
        return _MISSING_PLACEHOLDER
    return f"{value:.{digits}f} 倍"


def format_unit_price(value: float | None, digits: int = 4) -> str:
    """Format a per-unit price with grouping and trailing zeros trimmed."""
    if value is None:
        return _MISSING_PLACEHOLDER
    text = f"{value:,.{digits}f}".rstrip("0").rstrip(".")
    return text if text != "" else "0"


def format_significant(value: float, digits: int = 10) -> str:
    """Render a compact significant-digit number for audit/reconcile reports."""
    return f"{value:.{digits}g}"


def format_calc_value(value: float) -> str:
    """Render an arithmetic-calculator result without trailing zeros."""
    if value == 0.0:
        return "0"
    return f"{value:.15g}"


def format_epoch_bar_timestamp(timestamp: float, period: Period) -> str:
    """Render a Unix timestamp as a Beijing bar date or datetime."""
    moment = DateTime.fromtimestamp(timestamp, tz=CN_TZ).replace(tzinfo=None)
    if period in DATE_PERIODS:
        return moment.date().isoformat()
    return moment.isoformat()


__all__ = [
    "format_adjust_label",
    "format_calc_value",
    "format_code",
    "format_epoch_bar_timestamp",
    "format_grouped_number",
    "format_money",
    "format_multiple",
    "format_number",
    "format_percent",
    "format_ratio",
    "format_shares",
    "format_signed_percent",
    "format_significant",
    "format_text",
    "format_unit_price",
]
