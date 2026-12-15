"""Generated model submodule."""

import re
from dataclasses import dataclass
from datetime import date as Date
from enum import StrEnum
from typing import NewType, override

from golden_duckie.core.types import BarTimestamp, SecID


@dataclass(frozen=True, order=True)
class FiscalQuarter:
    """An A-share fiscal reporting period: year plus quarter 1-4.

    业绩报表 labels a period ``YYYYQn``; the three statement tables label the
    same period ``Q1`` / ``H1`` / ``Q3`` / ``FY``. This type is the single
    representation used by financial statement models and analysis tools.
    """

    year: int
    quarter: int

    def __post_init__(self) -> None:
        if not (1990 <= self.year <= 10000):
            raise ValueError(f"fiscal year out of range: {self.year}")
        if self.quarter not in (1, 2, 3, 4):
            raise ValueError(f"fiscal quarter must be 1-4, got {self.quarter}")

    @property
    def label(self) -> str:
        """``2026Q3`` — the 业绩报表 label."""
        return f"{self.year}Q{self.quarter}"

    @property
    def is_annual(self) -> bool:
        return self.quarter == 4

    def previous_year(self) -> FiscalQuarter:
        return FiscalQuarter(self.year - 1, self.quarter)

    @classmethod
    def parse(cls, text: str) -> FiscalQuarter:
        """Parse ``2026Q3``, ``2026H1``, ``2026Q2`` or ``2025FY``."""
        match = re.fullmatch(r"\s*(\d{4})\s*(Q[1-4]|H1|FY)\s*", text.upper())
        if match is None:
            raise ValueError(f"invalid fiscal period label: {text!r}")
        return cls(int(match.group(1)), _QUARTER_FROM_SUFFIX[match.group(2)])

    @classmethod
    def from_source_date(cls, value: Date | None) -> FiscalQuarter | None:
        """Derive the fiscal quarter from a quarter-end date."""
        if value is None:
            return None
        quarter = _QUARTER_FROM_MONTH.get(value.month)
        if quarter is None:
            return None
        return cls(value.year, quarter)

    @override
    def __str__(self) -> str:
        return self.label


class CompanyType(StrEnum):
    """Curated company type for the stocks in the research pool.

    Only types represented by the currently maintained stock documents are
    listed; extend this enum when a new company type enters the pool.
    """

    CYCLICAL = "周期"
    TECHNOLOGY = "科技"
    FINANCIAL = "金融"
    CONSUMER = "消费"
    UTILITY = "公用事业"
    NEW_ENERGY = "新能源"
    TELECOM = "通信"


class FundFlowMarketSegment(StrEnum):
    ALL = "all"
    SH = "sh"
    SZ = "sz"
    CYB = "cyb"
    KCB = "kcb"
    BJ = "bj"


class BoardKind(StrEnum):
    INDUSTRY = "industry"
    CONCEPT = "concept"


class StatementKind(StrEnum):
    INCOME = "income"
    BALANCE = "balance"
    CASHFLOW = "cashflow"


class DividendStatus(StrEnum):
    """Normalized implementation state of one cash-dividend event."""

    IMPLEMENTED = "implemented"
    APPROVED_NOT_IMPLEMENTED = "approved_not_implemented"
    PROPOSED = "proposed"
    UNKNOWN = "unknown"


class FundFlowScope(StrEnum):
    """Which fund-flow view get_fund_flow returns."""

    MARKET = "market"
    SECTOR = "sector"


class StockEventKind(StrEnum):
    """Which event/disclosure history get_events returns."""

    NUM_SHAREHOLDERS = "num_shareholders"
    DIVIDEND = "dividend"
    RESTRICTED_RELEASE = "restricted_release"


class HogQueryMode(StrEnum):
    YEAR_TREND = "yeartrend"
    PRICE_TREND = "pricetrend"


class HogProduct(StrEnum):
    """The hog-related products."""

    NATIONAL = "national"
    PIGLET = "piglet"
    SOW = "sow"
    PORK = "pork"
    CORN = "corn"
    SOYMEAL = "soymeal"
    LEAN_FUTURES = "lean_futures"


class ETFKind(StrEnum):
    ETF = "etf"
    QDII = "qdii"


class KlineShape(StrEnum):
    """Output layout for K-line tools: row records or column arrays."""

    ROWS = "rows"
    COLUMNS = "columns"


class ETFSort(StrEnum):
    PREMIUM_DESC = "premium_desc"
    DISCOUNT_DESC = "discount_desc"
    FUND_ID = "fund_id"


class PremiumSource(StrEnum):
    IOPV = "iopv"
    DISCOUNT = "discount"
    NAV = "nav"
    PRICE_VS_NAV = "price_vs_nav"


class MetalKey(StrEnum):
    COPPER = "copper"
    ALUMINUM = "aluminum"
    ZINC = "zinc"
    LEAD = "lead"
    NICKEL = "nickel"
    TIN = "tin"


class OilKey(StrEnum):
    SC = "sc"
    BRENT = "brent"
    WTI = "wti"


class CommodityKey(StrEnum):
    """Spot commodity benchmark price series identifiers."""

    SULFUR = "sulfur"
    UREA = "urea"
    MAP = "map"
    DAP = "dap"
    THERMAL_COAL = "thermal_coal"
    COKING_COAL = "coking_coal"
    HOG = "hog"
    CORN = "corn"
    SOYMEAL = "soymeal"
    LEAN_FUTURES = "lean_futures"
    COPPER = "copper"
    ALUMINUM = "aluminum"
    ZINC = "zinc"
    GERMANIUM = "germanium"
    STYRENE = "styrene"
    ETHYLENE_GLYCOL = "ethylene_glycol"
    PROPYLENE = "propylene"
    METHANOL = "methanol"
    YELLOW_PHOSPHORUS = "yellow_phosphorus"
    PHOSPHORIC_ACID = "phosphoric_acid"
    LDPE = "ldpe"
    HDPE = "hdpe"
    LLDPE = "lldpe"
    PP_RAWN = "pp_rawn"
    PP_FIBER = "pp_fiber"


class SnapshotCategory(StrEnum):
    """Category of an instrument in the reference market snapshot."""

    A_SHARES = "a_shares"
    HK = "hk"
    US = "us"
    GOLD = "gold"
    METALS = "metals"
    FX_BOND = "fx_bond"
    STRATEGY = "strategy"


class SearchKind(StrEnum):
    """Instrument-family tag returned with a search hit."""

    A_STOCK = "AStock"
    INDEX = "Index"
    FUND = "Fund"
    OTC_FUND = "OTCFUND"
    BOARD = "BK"
    FOR_PORTFOLIO_MANAGER = "FORPM"
    HK_PORTFOLIO_MANAGER = "HKPM"
    SNAPSHOT_CATEGORY = "SnapshotCategory"
    FUTURES = "Futures"
    FOREX = "Forex"
    RATE = "Rate"
    SPOT = "Spot"
    SPOT_METAL = "SpotMetal"
    OIL_FUTURES = "OilFutures"


@dataclass(frozen=True, slots=True)
class Instrument:
    """A tradable/quotable instrument referenced by a tool registry."""

    key: str
    label: str
    name: str
    secid: SecID
    unit: str
    aliases: tuple[str, ...]
    symbol: str | None = None
    exchange: str | None = None
    category: SnapshotCategory | None = None


@dataclass(frozen=True, slots=True)
class HogSpec:
    label: str
    unit: str
    query_mode: HogQueryMode
    indicator_id: int | None = None


@dataclass(frozen=True, slots=True)
class SearchHit:
    name: str
    pinyin: str | None
    market_label: str
    kind: SearchKind
    secid: SecID | None
    category: SnapshotCategory | None = None


@dataclass(frozen=True)
class InstrumentSearch:
    ok: bool
    keyword: str
    num_hits: int
    hits: list[SearchHit]
    has_more: bool = False


def build_instrument_hit(entry: Instrument, kind: SearchKind, market_label: str) -> SearchHit:
    """Turn a registry entry into a search hit."""
    return SearchHit(
        name=entry.name,
        pinyin=None,
        market_label=market_label,
        kind=kind,
        secid=entry.secid,
    )


type ColumnValue = BarTimestamp | str | int | float | None
StockCode = NewType("StockCode", str)
FundCode = NewType("FundCode", str)
_QUARTER_FROM_SUFFIX: dict[str, int] = {"Q1": 1, "H1": 2, "Q2": 2, "Q3": 3, "FY": 4, "Q4": 4}
_QUARTER_FROM_MONTH: dict[int, int] = {3: 1, 6: 2, 9: 3, 12: 4}
