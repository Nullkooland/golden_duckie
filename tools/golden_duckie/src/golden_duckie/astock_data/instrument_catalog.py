"""Static instrument registries used for lookup and secid canonicalization."""

from collections.abc import Callable, Iterable, Sequence

from golden_duckie.astock_data.models import (
    Instrument,
    SearchHit,
    SearchKind,
    SnapshotCategory,
    build_instrument_hit,
)
from golden_duckie.core.types import MarketType, SecID


def _build_snapshot_instrument(
    key: str,
    name: str,
    secid: SecID,
    unit: str,
    category: SnapshotCategory,
    aliases: tuple[str, ...],
) -> Instrument:
    return Instrument(
        key=key,
        label=name,
        name=name,
        secid=secid,
        unit=unit,
        aliases=aliases,
        category=category,
    )


SNAPSHOT_INSTRUMENTS: tuple[Instrument, ...] = (
    _build_snapshot_instrument(
        "000001",
        "上证指数",
        SecID(MarketType.SH, "000001"),
        "点",
        SnapshotCategory.A_SHARES,
        ("上证", "上证指数", "sh000001"),
    ),
    _build_snapshot_instrument(
        "399001",
        "深证成指",
        SecID(MarketType.SZ, "399001"),
        "点",
        SnapshotCategory.A_SHARES,
        ("深成指", "深证成指", "399001"),
    ),
    _build_snapshot_instrument(
        "399006",
        "创业板指",
        SecID(MarketType.SZ, "399006"),
        "点",
        SnapshotCategory.A_SHARES,
        ("创业板", "创业板指", "399006"),
    ),
    _build_snapshot_instrument(
        "000300",
        "沪深300",
        SecID(MarketType.SH, "000300"),
        "点",
        SnapshotCategory.A_SHARES,
        ("沪深300", "hs300", "000300"),
    ),
    _build_snapshot_instrument(
        "000905",
        "中证500",
        SecID(MarketType.SH, "000905"),
        "点",
        SnapshotCategory.A_SHARES,
        ("中证500", "zz500", "000905"),
    ),
    _build_snapshot_instrument(
        "000852",
        "中证1000",
        SecID(MarketType.SH, "000852"),
        "点",
        SnapshotCategory.A_SHARES,
        ("中证1000", "000852"),
    ),
    _build_snapshot_instrument(
        "000688",
        "科创50",
        SecID(MarketType.SH, "000688"),
        "点",
        SnapshotCategory.A_SHARES,
        ("科创50", "000688"),
    ),
    _build_snapshot_instrument(
        "HSI",
        "恒生指数",
        SecID(MarketType.GLOBAL_INDEX, "HSI"),
        "点",
        SnapshotCategory.HK,
        ("恒生", "恒指", "hsi"),
    ),
    _build_snapshot_instrument(
        "HSTECH",
        "恒生科技指数",
        SecID(MarketType.HK_INDEX, "HSTECH"),
        "点",
        SnapshotCategory.HK,
        ("恒生科技", "恒生科技指数", "hstech"),
    ),
    _build_snapshot_instrument(
        "DJIA",
        "道琼斯",
        SecID(MarketType.GLOBAL_INDEX, "DJIA"),
        "点",
        SnapshotCategory.US,
        ("道指", "道琼斯", "djia"),
    ),
    _build_snapshot_instrument(
        "SPX",
        "标普500",
        SecID(MarketType.GLOBAL_INDEX, "SPX"),
        "点",
        SnapshotCategory.US,
        ("标普", "标普500", "spx"),
    ),
    _build_snapshot_instrument(
        "NDX",
        "纳斯达克",
        SecID(MarketType.GLOBAL_INDEX, "NDX"),
        "点",
        SnapshotCategory.US,
        ("纳指", "纳斯达克", "ndx"),
    ),
    _build_snapshot_instrument(
        "SOX",
        "费城半导体指数",
        SecID(MarketType.US_INDEX, "SOX"),
        "点",
        SnapshotCategory.US,
        ("费半", "费城半导体", "sox"),
    ),
    _build_snapshot_instrument(
        "aum",
        "沪金主连",
        SecID(MarketType.SHFE, "aum"),
        "元/克",
        SnapshotCategory.GOLD,
        ("沪金", "沪金主连", "沪金主力", "aum"),
    ),
    _build_snapshot_instrument(
        "SHAU",
        "上海金",
        SecID(MarketType.SGE, "SHAU"),
        "元/克",
        SnapshotCategory.GOLD,
        ("上海金", "au99.99", "shau"),
    ),
    _build_snapshot_instrument(
        "XAU",
        "现货黄金",
        SecID(MarketType.GLOBAL_SPOT, "XAU"),
        "美元/盎司",
        SnapshotCategory.GOLD,
        ("现货黄金", "伦敦金", "xau"),
    ),
    _build_snapshot_instrument(
        "alspot1",
        "长江A00铝",
        SecID(MarketType.CNAL_SPOT, "alspot1"),
        "元/吨",
        SnapshotCategory.METALS,
        ("长江铝", "a00铝", "现货铝"),
    ),
    _build_snapshot_instrument(
        "cuspot3",
        "长江1#铜",
        SecID(MarketType.CNAL_SPOT, "cuspot3"),
        "元/吨",
        SnapshotCategory.METALS,
        ("长江铜", "1#铜", "现货铜"),
    ),
    _build_snapshot_instrument(
        "alm",
        "沪铝主连",
        SecID(MarketType.SHFE, "alm"),
        "元/吨",
        SnapshotCategory.METALS,
        ("沪铝", "沪铝主连", "沪铝主力", "alm"),
    ),
    _build_snapshot_instrument(
        "cum",
        "沪铜主连",
        SecID(MarketType.SHFE, "cum"),
        "元/吨",
        SnapshotCategory.METALS,
        ("沪铜", "沪铜主连", "沪铜主力", "cum"),
    ),
    _build_snapshot_instrument(
        "aom",
        "氧化铝主连",
        SecID(MarketType.SHFE, "aom"),
        "元/吨",
        SnapshotCategory.METALS,
        ("氧化铝", "氧化铝主连", "氧化铝主力", "ao", "aom"),
    ),
    _build_snapshot_instrument(
        "UDI",
        "美元指数",
        SecID(MarketType.GLOBAL_INDEX, "UDI"),
        "点",
        SnapshotCategory.FX_BOND,
        ("美元指数", "dxy", "udi"),
    ),
    _build_snapshot_instrument(
        "USDCNYC",
        "人民币中间价",
        SecID(MarketType.FX_FIXING, "USDCNYC"),
        "元",
        SnapshotCategory.FX_BOND,
        ("人民币中间价", "美元人民币中间价", "usdcnyc"),
    ),
    _build_snapshot_instrument(
        "US10Y",
        "美国10年期国债收益率",
        SecID(MarketType.US_TREASURY, "US10Y"),
        "%",
        SnapshotCategory.FX_BOND,
        ("美债10年", "美债10y", "美国10年期国债", "10y美债", "us10y"),
    ),
    _build_snapshot_instrument(
        "930955",
        "中证红利低波动100",
        SecID(MarketType.CSI, "930955"),
        "点",
        SnapshotCategory.STRATEGY,
        ("红利低波100", "红利低波", "中证红利低波动100", "中证红利低波100", "930955"),
    ),
    _build_snapshot_instrument(
        "lhm",
        "生猪主连",
        SecID(MarketType.DCE, "lhm"),
        "元/吨",
        SnapshotCategory.STRATEGY,
        ("生猪主连", "生猪主力", "生猪期货", "lhm"),
    ),
    _build_snapshot_instrument(
        "brent",
        "布伦特原油",
        SecID(MarketType.ICE, "B00Y"),
        "美元/桶",
        SnapshotCategory.STRATEGY,
        ("布伦特", "布伦特原油", "布油", "brent", "b00y"),
    ),
)


METAL_SPOT: tuple[Instrument, ...] = (
    Instrument(
        key="copper",
        label="铜",
        name="长江有色均价（1#铜）",
        secid=SecID(MarketType.CNAL_SPOT, "cuspot3"),
        unit="元/吨",
        aliases=(
            "铜",
            "铜价",
            "现货铜",
            "铜现货",
            "1#铜",
            "电解铜",
            "阴极铜",
            "cu",
            "copper",
        ),
        symbol="CU",
        category=SnapshotCategory.METALS,
    ),
    Instrument(
        key="aluminum",
        label="铝",
        name="长江有色均价：铝A00",
        secid=SecID(MarketType.CNAL_SPOT, "alspot1"),
        unit="元/吨",
        aliases=(
            "铝",
            "铝价",
            "现货铝",
            "a00铝",
            "铝锭",
            "电解铝",
            "al",
            "aluminum",
            "aluminium",
        ),
        symbol="AL",
        category=SnapshotCategory.METALS,
    ),
    Instrument(
        key="zinc",
        label="锌",
        name="长江有色均价：0#锌",
        secid=SecID(MarketType.CNAL_SPOT, "znspot1"),
        unit="元/吨",
        aliases=("锌", "锌价", "0#锌", "锌锭", "zn", "zinc"),
        symbol="ZN",
        category=SnapshotCategory.METALS,
    ),
    Instrument(
        key="lead",
        label="铅",
        name="长江有色均价：1#铅",
        secid=SecID(MarketType.CNAL_SPOT, "pbspot1"),
        unit="元/吨",
        aliases=("铅", "铅价", "1#铅", "铅锭", "pb", "lead"),
        symbol="PB",
        category=SnapshotCategory.METALS,
    ),
    Instrument(
        key="nickel",
        label="镍",
        name="长江有色均价：1#镍板",
        secid=SecID(MarketType.CNAL_SPOT, "nispot1"),
        unit="元/吨",
        aliases=("镍", "镍价", "1#镍", "镍板", "电解镍", "ni", "nickel"),
        symbol="NI",
        category=SnapshotCategory.METALS,
    ),
    Instrument(
        key="tin",
        label="锡",
        name="长江有色均价：1#锡",
        secid=SecID(MarketType.CNAL_SPOT, "snspot1"),
        unit="元/吨",
        aliases=("锡", "锡价", "1#锡", "锡锭", "sn", "tin"),
        symbol="SN",
        category=SnapshotCategory.METALS,
    ),
)


OIL_SERIES: tuple[Instrument, ...] = (
    Instrument(
        key="sc",
        label="上海原油",
        name="原油主连",
        secid=SecID(MarketType.INE, "scm"),
        unit="元/桶",
        aliases=("上海原油", "国内原油", "沪原油", "原油主连", "ine", "sc", "scm"),
        symbol="SC",
        exchange="上期能源 INE",
    ),
    Instrument(
        key="brent",
        label="布伦特原油",
        name="布伦特原油当月连续",
        secid=SecID(MarketType.ICE, "B00Y"),
        unit="USD/桶",
        aliases=("布伦特", "布伦特原油", "布油", "brent", "b00y"),
        symbol="BRENT",
        exchange="ICE",
    ),
    Instrument(
        key="wti",
        label="WTI原油",
        name="NYMEX原油",
        secid=SecID(MarketType.NYMEX, "CL00Y"),
        unit="USD/桶",
        aliases=("wti", "美油", "美国原油", "纽约原油", "西德克萨斯", "nymex", "cl00y"),
        symbol="WTI",
        exchange="NYMEX",
    ),
)


_ALL_INSTRUMENTS: tuple[Instrument, ...] = (
    *SNAPSHOT_INSTRUMENTS,
    *METAL_SPOT,
    *OIL_SERIES,
)
_INSTRUMENT_BY_SECID: dict[SecID, Instrument] = {entry.secid: entry for entry in _ALL_INSTRUMENTS}


def get_instrument_name(secid: SecID) -> str:
    """Return the registry display name for a secid, or the secid string."""
    entry = _INSTRUMENT_BY_SECID.get(secid)
    return entry.name if entry is not None else str(secid)


def _entry_aliases(entry: Instrument, *, include_name: bool) -> set[str]:
    aliases = {
        entry.label.lower(),
        entry.key.lower(),
        (entry.symbol or "").lower(),
        *(alias.lower() for alias in entry.aliases),
    }
    if include_name:
        aliases.add(entry.name.lower())
    return aliases


def search_instrument_registry(
    entries: Sequence[Instrument],
    keyword: str,
    limit: int,
    *,
    kind: SearchKind,
    market_label: str,
    all_keywords: frozenset[str] = frozenset(),
    include_name: bool = False,
) -> list[SearchHit]:
    """Match one instrument registry by normalized alias/keyword lookup."""
    query = keyword.strip().lower().replace(" ", "")
    if not query:
        return []
    if query in all_keywords:
        chosen = list(entries)
    else:
        chosen = [
            entry for entry in entries if query in _entry_aliases(entry, include_name=include_name)
        ]
    return [build_instrument_hit(entry, kind, market_label) for entry in chosen[:limit]]


SNAPSHOT_CATEGORY_LABELS: dict[SnapshotCategory, str] = {
    SnapshotCategory.A_SHARES: "A股",
    SnapshotCategory.HK: "港股",
    SnapshotCategory.US: "美股",
    SnapshotCategory.GOLD: "黄金",
    SnapshotCategory.METALS: "有色",
    SnapshotCategory.FX_BOND: "汇率与利率",
    SnapshotCategory.STRATEGY: "策略参考",
}

SNAPSHOT_SEARCH_ALIASES: dict[str, SnapshotCategory] = {
    "a股": SnapshotCategory.A_SHARES,
    "港股": SnapshotCategory.HK,
    "美股": SnapshotCategory.US,
    "黄金": SnapshotCategory.GOLD,
    "有色": SnapshotCategory.METALS,
    "商品": SnapshotCategory.METALS,
    "汇率": SnapshotCategory.FX_BOND,
    "利率": SnapshotCategory.FX_BOND,
    "汇率与利率": SnapshotCategory.FX_BOND,
    "策略": SnapshotCategory.STRATEGY,
    "策略参考": SnapshotCategory.STRATEGY,
}

_METAL_ALL_KEYWORDS: frozenset[str] = frozenset(
    ["长江有色", "有色现货", "现货金属", "金属现货", "有色金属", "金属价格"]
)
_OIL_ALL_KEYWORDS: frozenset[str] = frozenset(
    ["原油", "油价", "原油期货", "期货原油", "oil", "crude", "crudeoil"]
)
_FUTURES_MARKETS: frozenset[MarketType] = frozenset(
    {MarketType.ICE, MarketType.SHFE, MarketType.DCE}
)


def search_categories(keyword: str) -> list[SearchHit]:
    """Translate a Chinese category word to the SnapshotCategory enum key."""
    query = keyword.strip().lower().replace(" ", "")
    category = SNAPSHOT_SEARCH_ALIASES.get(query)
    if category is None:
        return []
    return [
        SearchHit(
            name=f"{SNAPSHOT_CATEGORY_LABELS[category]}（行情快照分类）",
            pinyin=None,
            market_label="组合面板",
            kind=SearchKind.SNAPSHOT_CATEGORY,
            secid=None,
            category=category,
        )
    ]


def _snapshot_aliases(entry: Instrument) -> set[str]:
    return {
        entry.name.lower(),
        str(entry.secid).lower(),
        entry.secid.code.lower(),
        *(alias.lower() for alias in entry.aliases),
    }


def _classify_snapshot(entry: Instrument) -> tuple[SearchKind, str]:
    if entry.secid.market in _FUTURES_MARKETS:
        return SearchKind.FUTURES, "期货"
    if entry.category is SnapshotCategory.FX_BOND:
        if entry.secid == SecID(MarketType.GLOBAL_INDEX, "UDI"):
            return SearchKind.INDEX, "指数"
        return (SearchKind.FOREX, "外汇") if entry.unit == "元" else (SearchKind.RATE, "利率")
    if entry.category in {SnapshotCategory.GOLD, SnapshotCategory.METALS}:
        return SearchKind.SPOT, "现货"
    return SearchKind.INDEX, "指数"


def search_entries(keyword: str, limit: int) -> list[SearchHit]:
    query = keyword.strip().lower().replace(" ", "")
    if not query:
        return []
    category = SNAPSHOT_SEARCH_ALIASES.get(query)
    results: list[SearchHit] = []
    for entry in SNAPSHOT_INSTRUMENTS:
        matched = (
            entry.category is category
            if category is not None
            else query in _snapshot_aliases(entry)
        )
        if not matched:
            continue
        kind, market_label = _classify_snapshot(entry)
        results.append(build_instrument_hit(entry, kind, market_label))
        if len(results) >= limit:
            break
    return results


def search_metals(keyword: str, limit: int) -> list[SearchHit]:
    return search_instrument_registry(
        METAL_SPOT,
        keyword,
        limit,
        kind=SearchKind.SPOT_METAL,
        market_label="现货",
        all_keywords=_METAL_ALL_KEYWORDS,
    )


def search_oils(keyword: str, limit: int) -> list[SearchHit]:
    return search_instrument_registry(
        OIL_SERIES,
        keyword,
        limit,
        kind=SearchKind.OIL_FUTURES,
        market_label="期货",
        all_keywords=_OIL_ALL_KEYWORDS,
        include_name=True,
    )


def select_registry_entries[E](
    entries: Sequence[Instrument],
    raw_keys: Iterable[str] | None,
    enum_type: Callable[[str], E],
    *,
    error_message: Callable[[object], str],
) -> list[Instrument]:
    """Select deduplicated registry entries by enum key with a clear input error."""
    from golden_duckie.core.errors import InvalidInputError

    if not raw_keys:
        return list(entries)
    by_key = {entry.key: entry for entry in entries}
    chosen: list[Instrument] = []
    seen: set[E] = set()
    for raw in raw_keys:
        try:
            key = enum_type(raw)
        except ValueError as exc:
            raise InvalidInputError(error_message(raw)) from exc
        if key in seen:
            continue
        entry = by_key[str(key)]
        chosen.append(entry)
        seen.add(key)
    return chosen


__all__ = [
    "METAL_SPOT",
    "OIL_SERIES",
    "SNAPSHOT_CATEGORY_LABELS",
    "SNAPSHOT_INSTRUMENTS",
    "SNAPSHOT_SEARCH_ALIASES",
    "get_instrument_name",
    "search_categories",
    "search_entries",
    "search_instrument_registry",
    "search_metals",
    "search_oils",
    "select_registry_entries",
]
