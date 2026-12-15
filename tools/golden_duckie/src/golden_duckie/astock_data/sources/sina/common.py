"""Shared constants."""

from __future__ import annotations

from golden_duckie.core.types import MarketType, Period, SecID

_SINA_REFERER: str = "https://finance.sina.com.cn/"
_SINA_HKD_CNY_URL: str = "https://hq.sinajs.cn/list=fx_shkdcny"
_SINA_KLINE_HOST: str = "https://quotes.sina.cn"
_SINA_KLINE_PATH: str = "cn/api/json_v2.php/CN_MarketDataService.getKLineData"
_SINA_QUOTE_HOST: str = "https://hq.sinajs.cn"
_SINA_QUOTE_PATH: str = "rn="
_SINA_FUTURES_HOST: str = "https://stock2.finance.sina.com.cn"
_SINA_GLOBAL_FUTURES_PATH: str = (
    "futures/api/jsonp.php/var%20t=/GlobalFuturesService.getGlobalFuturesDailyKLine"
)
_SINA_INNER_FUTURES_PATH: str = (
    "futures/api/jsonp.php/var%20t=/InnerFuturesNewService.getDailyKLine"
)
_SINA_FUTURES_SYMBOLS: dict[SecID, tuple[str, str]] = {
    SecID(MarketType.GLOBAL_SPOT, "XAU"): ("global", "XAU"),
    SecID(MarketType.NYMEX, "CL00Y"): ("global", "CL"),
    SecID(MarketType.ICE, "B00Y"): ("global", "OIL"),
    SecID(MarketType.SHFE, "aum"): ("inner", "AU0"),
    SecID(MarketType.SHFE, "cum"): ("inner", "CU0"),
    SecID(MarketType.SHFE, "alm"): ("inner", "AL0"),
    SecID(MarketType.SHFE, "aom"): ("inner", "AO0"),
    SecID(MarketType.DCE, "lhm"): ("inner", "LH0"),
    SecID(MarketType.INE, "scm"): ("inner", "SC0"),
}
_SINA_FUTURES_QUOTE_SYMBOLS: dict[SecID, str] = {
    secid: f"{'hf' if scope == 'global' else 'nf'}_{symbol}"
    for secid, (scope, symbol) in _SINA_FUTURES_SYMBOLS.items()
}
_SINA_FINANCE_HOST: str = "https://quotes.sina.cn"
_SINA_FINANCE_PATH: str = "cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022"
_SINA_FINANCE_INCOME: str = "lrb"
_SINA_FINANCE_BALANCE: str = "fzb"
_SINA_FINANCE_CASHFLOW: str = "llb"
SOURCE_KEY: str = "sina"
SOURCE_NAME: str = "新浪"
FUTURES_SOURCE_NAME: str = f"{SOURCE_NAME}期货"
_SINA_PERIOD_SCALE: dict[Period, str] = {
    Period.MIN5: "5",
    Period.MIN15: "15",
    Period.MIN30: "30",
    Period.MIN60: "60",
    Period.DAILY: "240",
    Period.WEEKLY: "1200",
    Period.MONTHLY: "7200",
}
