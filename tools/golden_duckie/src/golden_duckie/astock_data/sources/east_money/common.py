"""Shared constants."""

from __future__ import annotations

from datetime import date as Date
from typing import NamedTuple

from golden_duckie.astock_data.models import (
    BoardKind,
    FiscalQuarter,
    FundFlowMarketSegment,
    SearchKind,
    StatementKind,
)
from golden_duckie.core.http import DEFAULT_HEADERS
from golden_duckie.core.types import Adjust, MarketType, Period

_EAST_MONEY_REFERER: str = "https://data.eastmoney.com/"
_HEADERS: dict[str, str] = {
    **DEFAULT_HEADERS,
    "Referer": _EAST_MONEY_REFERER,
    "Accept": "application/json, text/javascript, */*; q=0.01",
}
SOURCE_KEY: str = "east_money"
SOURCE_NAME: str = "东方财富"
SHORT_NAME: str = "东财"
SNAPSHOT_SOURCE: str = f"{SOURCE_NAME} · 行情快照"
OIL_SOURCE: str = f"{SOURCE_NAME} · 原油期货"
SPOT_METAL_SOURCE: str = "长江有色均价"
DATACENTER_SOURCE: str = "东财数据中心"
PUSH2_STATUS: str = "push2 不可用"
_LEGACY_DATACENTER_HOST: str = "https://datacenter.eastmoney.com"
_LEGACY_DATACENTER_PATH: str = "api/data/get"
_TREASURY_YIELD_REPORT: str = "RPTA_WEB_TREASURYYIELD"
_TREASURY_YIELD_TOKEN: str = "894050c76af8597a853f5b408b759f5d"
_US10Y_FIELD: str = "EMG00001310"
_CN2Y_FIELD: str = "EMM00588704"
_CN5Y_FIELD: str = "EMM00166462"
_CN10Y_FIELD: str = "EMM00166466"
_CN30Y_FIELD: str = "EMM00166469"
_CN_SPREAD_10Y_2Y_FIELD: str = "EMM01276014"
_FUND_HOST: str = "https://fund.eastmoney.com"
_FUND_REFERER: str = f"{_FUND_HOST}/"
_FUND_JS_PATH: str = "pingzhongdata/{code}.js"
_QUOTE_HOST: str = "https://push2.eastmoney.com"
_QUOTE_DELAY_HOST: str = "https://push2delay.eastmoney.com"
_KLINE_HOST: str = "https://push2his.eastmoney.com"
_SEARCH_HOST: str = "https://searchapi.eastmoney.com"
_REPORT_API_HOST: str = "https://reportapi.eastmoney.com"
_DATACENTER_HOST: str = "https://datacenter-web.eastmoney.com"
_PUSH2EX_HOST: str = "https://push2ex.eastmoney.com"
_QUOTE_STOCK_PATH: str = "api/qt/stock/get"
_QUOTE_CLIST_PATH: str = "api/qt/clist/get"
_QUOTE_ULIST_PATH: str = "api/qt/ulist.np/get"
_KLINE_PATH: str = "api/qt/stock/kline/get"
_FFLOW_PATH: str = "api/qt/stock/fflow/daykline/get"
_SUGGEST_PATH: str = "api/suggest/get"
_DATACENTER_PATH: str = "api/data/v1/get"
_ZT_POOL_PATH: str = "getTopicZTPool"
_SEARCH_SUGGEST_TYPE: str = "14"
_REPORT_LIST_PATH: str = "report/list"
_PDF_URL_TEMPLATE: str = "https://pdf.dfcfw.com/pdf/H3_{info_code}_1.pdf"
_EMWEB_HOLDER_URL: str = (
    "https://emweb.securities.eastmoney.com/PC_HSF10/ShareholderResearch/PageAjax"
)
_CLIST_UT: str = "bd1d9ddb04089700cf9c27f6f7426281"
_ZT_POOL_UT: str = "7eea3edcaed734bea9cbfc24409ed989"
_FFLOW_UT: str = "b2884a393a59ad64002292a3e90d46a5"
_ZT_POOL_DPT: str = "wz.ztzt"
_QUOTE_FIELDS: str = (
    "f43,f44,f45,f46,f47,f48,f50,f51,f52,f57,f58,f60,f71,f86,"
    "f116,f117,f162,f164,f167,f168,f169,f170,f171"
)
_KLINE_FIELDS1: str = "f1,f2,f3,f4,f5,f6"
_KLINE_FIELDS2: str = "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
_ULIST_QUOTE_FIELDS: str = "f2,f3,f4,f12,f13,f14,f15,f16,f17,f18"
_ULIST_PANEL_FIELDS: str = "f2,f3,f4,f5,f6,f12,f13,f14,f15,f16,f17,f18,f124"
_FFLOW_FIELDS1: str = "f1,f2,f3,f7"
_FFLOW_FIELDS2: str = "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65"
_CLIST_SORT_FIELD_DEFAULT: str = "f62"
_CLIST_SORT_FIELD_CHANGE: str = "f3"
FUTURES_MARKET_IDS: frozenset[MarketType] = frozenset(
    {MarketType.ICE, MarketType.SHFE, MarketType.DCE}
)
SEARCH_ALLOWED_CLASSES: frozenset[SearchKind] = frozenset(
    [
        SearchKind.A_STOCK,
        SearchKind.INDEX,
        SearchKind.FUND,
        SearchKind.OTC_FUND,
        SearchKind.BOARD,
        SearchKind.FOR_PORTFOLIO_MANAGER,
        SearchKind.HK_PORTFOLIO_MANAGER,
    ]
)
_FUND_FLOW_FS: dict[FundFlowMarketSegment, str] = {
    FundFlowMarketSegment.ALL: "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048",
    FundFlowMarketSegment.SH: "m:1+t:2,m:1+t:23",
    FundFlowMarketSegment.SZ: "m:0+t:6,m:0+t:80",
    FundFlowMarketSegment.CYB: "m:0+t:80",
    FundFlowMarketSegment.KCB: "m:1+t:23",
    FundFlowMarketSegment.BJ: "m:0+t:81+s:2048",
}
_SECTOR_FS: dict[BoardKind, str] = {
    BoardKind.INDUSTRY: "m:90+t:2",
    BoardKind.CONCEPT: "m:90+t:3",
}
_BOARD_FS_TEMPLATE: str = "b:{code} f:!50"
_BOARD_STOCK_FIELDS: str = "f2,f3,f5,f6,f8,f9,f12,f14,f20,f21,f23,f62"
_MAIN_FUND_FIELDS: str = "f12,f14,f2,f3,f62,f66,f70,f76,f78,f184"
_SECTOR_FLOW_FIELDS: str = "f12,f14,f3,f62,f184,f128,f136"
_PERIOD_KLT: dict[Period, int] = {
    Period.DAILY: 101,
    Period.WEEKLY: 102,
    Period.MONTHLY: 103,
    Period.MIN5: 5,
    Period.MIN15: 15,
    Period.MIN30: 30,
    Period.MIN60: 60,
}
_ADJUST_FQT: dict[Adjust, int] = {
    Adjust.NONE: 0,
    Adjust.FORWARD: 1,
    Adjust.BACKWARD: 2,
}
STATEMENT_REPORTS: dict[StatementKind, str] = {
    StatementKind.INCOME: "RPT_F10_FINANCE_GINCOME",
    StatementKind.BALANCE: "RPT_F10_FINANCE_GBALANCE",
    StatementKind.CASHFLOW: "RPT_F10_FINANCE_GCASHFLOW",
}
_STATEMENT_REPORT_CANDIDATES: dict[StatementKind, tuple[str, ...]] = {
    StatementKind.INCOME: (
        "RPT_F10_FINANCE_GINCOME",
        "RPT_F10_FINANCE_BINCOME",
        "RPT_F10_FINANCE_IINCOME",
    ),
    StatementKind.BALANCE: (
        "RPT_F10_FINANCE_GBALANCE",
        "RPT_F10_FINANCE_BBALANCE",
        "RPT_F10_FINANCE_IBALANCE",
    ),
    StatementKind.CASHFLOW: (
        "RPT_F10_FINANCE_GCASHFLOW",
        "RPT_F10_FINANCE_BCASHFLOW",
        "RPT_F10_FINANCE_ICASHFLOW",
    ),
}
REPORT_FINANCIAL: str = "RPT_LICO_FN_CPD"
REPORT_FINANCIAL_INDICATORS: str = "RPT_F10_FINANCE_MAINFINADATA"
REPORT_BALANCE_DETAIL: str = "RPT_F10_FINANCE_GBALANCE"
_REPORT_EQUITY_STRUCTURE: str = "RPT_F10_EH_EQUITY"
_REPORT_BASIC_ORGINFO: str = "RPT_F10_BASIC_ORGINFO"
_REPORT_INDEX_CONSTITUENT: str = "RPT_INDEX_CONSTITUENT"
_BALANCE_DETAIL_REPORTS: tuple[str, ...] = (
    "RPT_F10_FINANCE_GBALANCE",  # general corporates
    "RPT_F10_FINANCE_BBALANCE",  # banks
    "RPT_F10_FINANCE_IBALANCE",  # insurers
)
_REPORT_NUM_SHAREHOLDERS: str = "RPT_HOLDERNUM_DET"
_REPORT_DIVIDEND: str = "RPT_SHAREBONUS_DET"
_REPORT_RESTRICTED_RELEASE: str = "RPT_LIFT_STAGE"
_HOLDER_COLUMNS: str = (
    "SECURITY_CODE,SECURITY_NAME_ABBR,END_DATE,PRE_END_DATE,HOLDER_NUM,"
    "PRE_HOLDER_NUM,HOLDER_NUM_CHANGE,HOLDER_NUM_RATIO,INTERVAL_CHRATE,"
    "AVG_MARKET_CAP,AVG_HOLD_NUM,TOTAL_MARKET_CAP,TOTAL_A_SHARES,"
    "HOLD_NOTICE_DATE,CHANGE_REASON"
)
_RESTRICTED_COLUMNS: str = (
    "SECURITY_CODE,SECURITY_NAME_ABBR,FREE_DATE,CURRENT_FREE_SHARES,"
    "ABLE_FREE_SHARES,LIFT_MARKET_CAP,FREE_SHARES_TYPE,BATCH_HOLDER_NUM,"
    "FREE_RATIO,TOTAL_RATIO,B20_ADJCHRATE,A20_ADJCHRATE"
)


class _StatementDates(NamedTuple):
    """The three columns every statement row shares."""

    period: FiscalQuarter | None
    report_date: Date | None
    notice_date: Date | None
