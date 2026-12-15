"""Generated model submodule."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date as Date
from datetime import time as Time
from enum import StrEnum
from pathlib import Path

from golden_duckie.core.types import SecID

from .common import (
    CompanyType,
    DividendStatus,
    FiscalQuarter,
    FundFlowScope,
    StatementKind,
    StockCode,
    StockEventKind,
)


@dataclass(frozen=True, slots=True)
class FundFlowRecord:
    stock_code: StockCode | None
    name: str | None
    price: float | None
    change_ratio: float | None
    main_net_inflow: float | None
    main_net_inflow_text: str
    main_net_ratio: float | None
    super_large_net: float | None
    large_net: float | None
    medium_net: float | None
    small_net: float | None


@dataclass(frozen=True, slots=True)
class SectorFlowRecord:
    board_code: str | None
    name: str | None
    change_ratio: float | None
    main_net_inflow: float | None
    main_net_inflow_text: str
    main_net_ratio: float | None
    leading_stock: str
    leading_change_ratio: float | None


@dataclass(frozen=True, slots=True)
class _FinancialPeriodBase:
    """Common reporting-period fields shared by financial statement rows."""

    period: FiscalQuarter | None
    report_date: Date | None
    notice_date: Date | None


@dataclass(frozen=True, slots=True)
class FinancialSummaryRow(_FinancialPeriodBase):
    revenue: float | None
    revenue_text: str
    revenue_yoy: float | None
    revenue_qoq: float | None
    net_profit: float | None
    net_profit_text: str
    net_profit_yoy: float | None
    net_profit_qoq: float | None
    eps: float | None
    bps: float | None
    roe: float | None
    gross_margin: float | None
    operating_cashflow_per_share: float | None
    net_profit_deducted: float | None = None
    net_profit_deducted_yoy: float | None = None
    not_applicable_fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class IncomeStatementRow(_FinancialPeriodBase):
    """One 利润表摘要 period. Cumulative year-to-date CNY."""

    revenue: float | None
    revenue_text: str
    revenue_yoy: float | None
    operating_cost: float | None
    operating_cost_yoy: float | None
    total_operating_cost: float | None
    total_operating_cost_yoy: float | None
    selling_expense: float | None
    admin_expense: float | None
    finance_expense: float | None
    operating_profit: float | None
    operating_profit_yoy: float | None
    total_profit: float | None
    income_tax: float | None
    net_profit: float | None
    net_profit_text: str
    net_profit_yoy: float | None
    net_profit_deducted: float | None
    net_profit_deducted_yoy: float | None
    taxes_surcharges: float | None = None
    research_expense: float | None = None
    investment_income: float | None = None
    fair_value_change_income: float | None = None
    other_income: float | None = None
    asset_disposal_income: float | None = None
    credit_impairment_loss: float | None = None
    asset_impairment_loss: float | None = None
    non_operating_income: float | None = None
    non_operating_expense: float | None = None
    minority_interest_income: float | None = None
    interest_expense: float | None = None
    interest_income: float | None = None
    net_profit_total: float | None = None


@dataclass(frozen=True, slots=True)
class BalanceSheetRow(_FinancialPeriodBase):
    """One 资产负债表摘要 period. Cumulative year-to-date CNY."""

    total_assets: float | None
    total_assets_text: str
    total_assets_yoy: float | None
    total_liabilities: float | None
    total_liabilities_text: str
    total_liabilities_yoy: float | None
    total_equity: float | None
    total_equity_text: str
    total_equity_yoy: float | None
    debt_asset_ratio: float | None
    current_ratio: float | None
    cash: float | None
    cash_yoy: float | None
    accounts_receivable: float | None
    accounts_receivable_yoy: float | None
    inventory: float | None
    inventory_yoy: float | None
    fixed_assets: float | None
    accounts_payable: float | None
    accounts_payable_yoy: float | None
    advance_receipts: float | None
    total_current_assets: float | None = None
    total_current_liab: float | None = None
    contract_asset: float | None = None
    contract_liab: float | None = None
    trade_finasset: float | None = None
    other_current_asset: float | None = None
    other_noncurrent_finasset: float | None = None
    cip: float | None = None
    intangible_asset: float | None = None
    goodwill: float | None = None
    defer_tax_asset: float | None = None
    defer_tax_liab: float | None = None
    right_of_use_asset: float | None = None
    not_applicable_fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CashflowStatementRow(_FinancialPeriodBase):
    """One 现金流量表摘要 period. Cumulative year-to-date CNY."""

    operating_cashflow: float | None
    operating_cashflow_text: str
    operating_cashflow_yoy: float | None
    investing_cashflow: float | None
    investing_cashflow_yoy: float | None
    financing_cashflow: float | None
    financing_cashflow_yoy: float | None
    cash_change: float | None
    cash_change_yoy: float | None
    cash_received_from_sales: float | None
    cash_received_from_sales_yoy: float | None
    staff_cash: float | None
    staff_cash_yoy: float | None
    capital_expenditure: float | None
    capital_expenditure_yoy: float | None
    investment_income_cash: float | None
    depreciation_fixed_assets: float | None = None
    amortization_intangible: float | None = None
    amortization_right_of_use: float | None = None
    depreciation_oil_gas: float | None = None
    amortization_long_prepaid: float | None = None
    asset_impairment: float | None = None
    paid_taxes: float | None = None
    paid_interest: float | None = None
    dividend_interest_paid: float | None = None
    working_capital_receivables: float | None = None
    working_capital_payables: float | None = None
    inventory_reduce: float | None = None


@dataclass(frozen=True)
class FinancialReport:
    """Full financial report bundle: summary plus the three statements.

    All financial data for one stock: 业绩报表 plus the three statements.

    ``count`` is the total number of rows across ``summary``, ``income``,
    ``balance`` and ``cashflow``; every list holds up to ``periods`` rows.
    """

    ok: bool
    secid: SecID
    name: str | None
    industry: CompanyType | None
    unit: str
    num_rows: int
    summary: list[FinancialSummaryRow]
    income: list[IncomeStatementRow]
    balance: list[BalanceSheetRow]
    cashflow: list[CashflowStatementRow]
    has_more: bool = False
    source: str = "east_money"


@dataclass(frozen=True, slots=True)
class BalanceSheetDetailRow(_FinancialPeriodBase):
    """Detailed balance-sheet items for ROIC and share-count work (CNY).

    ``interest_bearing_debt`` sums short loan, short bond payable, current
    portion of non-current liabilities, long loan, bond payable and lease
    liability; ``net_debt`` is that total minus cash.
    """

    short_loan: float | None
    short_bond_payable: float | None
    noncurrent_liab_1year: float | None
    long_loan: float | None
    bond_payable: float | None
    lease_liab: float | None
    interest_bearing_debt: float | None
    interest_bearing_debt_text: str
    cash: float | None
    net_debt: float | None
    net_debt_text: str
    total_assets: float | None
    total_liabilities: float | None
    total_equity: float | None
    parent_equity: float | None
    minority_equity: float | None
    share_capital: float | None
    treasury_shares: float | None
    total_current_assets: float | None = None
    total_current_liab: float | None = None
    contract_asset: float | None = None
    contract_liab: float | None = None
    trade_finasset: float | None = None
    other_current_asset: float | None = None
    other_noncurrent_finasset: float | None = None
    cip: float | None = None
    intangible_asset: float | None = None
    goodwill: float | None = None
    defer_tax_asset: float | None = None
    defer_tax_liab: float | None = None
    right_of_use_asset: float | None = None


@dataclass(frozen=True)
class BalanceDetail:
    ok: bool
    secid: SecID
    name: str | None
    unit: str
    num_rows: int
    rows: list[BalanceSheetDetailRow]
    has_more: bool = False
    source: str = "east_money"


@dataclass(frozen=True, slots=True)
class FinancialIndicatorRow(_FinancialPeriodBase):
    """One 主要指标 period from EastMoney F10 (percentage fields as decimal ratios)."""

    roic: float | None
    roic_yoy: float | None
    tax_rate: float | None
    per_ebit: float | None
    rd_expend: float | None
    total_share: float | None
    roe_weighted: float | None
    gross_margin: float | None
    net_margin: float | None
    interest_coverage: float | None
    fcff_forward: float | None
    fcff_back: float | None
    net_interest_spread: float | None = None
    net_interest_margin: float | None = None
    non_performing_loan_ratio: float | None = None
    loan_provision_ratio: float | None = None
    provision_coverage_ratio: float | None = None
    cet1_ratio: float | None = None
    tier1_capital_ratio: float | None = None
    capital_adequacy_ratio: float | None = None
    overdue_loans: float | None = None
    non_performing_loan_balance: float | None = None
    gross_loans: float | None = None
    total_deposits: float | None = None


class SegmentSplitType(StrEnum):
    """Main-business revenue split dimension."""

    BY_PRODUCT = "按产品"
    BY_INDUSTRY = "按行业"
    BY_REGION = "按地区"


@dataclass(frozen=True, slots=True)
class SegmentRevenueRow:
    """One 主营业务构成 row (by product / industry / region) for a report period."""

    report_date: Date | None
    report_type: str | None
    split_type: SegmentSplitType | None
    item_name: str | None
    revenue: float | None
    revenue_text: str
    revenue_ratio: float | None
    cost: float | None
    cost_text: str
    gross_profit: float | None
    gross_margin: float | None
    total_revenue: float | None


@dataclass(frozen=True)
class SegmentRevenue:
    """Main-business revenue/cost/margin breakdown by period and split type."""

    ok: bool
    secid: SecID
    name: str | None
    unit: str
    num_rows: int
    rows: list[SegmentRevenueRow]
    note: str = ""


class AnnouncementPdfStatus(StrEnum):
    """Outcome of downloading and parsing one announcement PDF."""

    OK = "ok"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class AnnouncementPdf:
    """Announcement PDF download/parse outcome (path may be cached on success/failure)."""

    status: AnnouncementPdfStatus
    path: Path | None = None
    num_pages: int = 0
    excerpt: str = ""
    error: str = ""

    def __post_init__(self) -> None:
        if self.status is AnnouncementPdfStatus.OK:
            if self.path is None:
                raise ValueError("ok PDF status requires a path")
            if self.error != "":
                raise ValueError("ok PDF status must not include error")
        else:
            if self.error == "":
                raise ValueError("error PDF status requires an error message")
            if self.num_pages != 0 or self.excerpt != "":
                raise ValueError("error PDF status must not include pages or excerpt")


@dataclass(frozen=True, slots=True)
class StockAnnouncementRecord:
    date: Date | None
    title: str | None
    category: str | None
    summary: str | None
    url: str | None
    pdf_url: str | None
    announcement_id: str | None
    pdf: AnnouncementPdf | None = None


@dataclass(frozen=True)
class StockAnnouncements:
    ok: bool
    secid: SecID
    name: str | None
    source: str
    num_announcements_returned: int
    num_announcements_total: int | None
    announcements: list[StockAnnouncementRecord]
    has_more: bool = False
    note: str = ""


@dataclass(frozen=True, slots=True)
class AnnouncementSearchHit:
    """One web-search hit used to locate an announcement title/date."""

    title: str | None
    url: str | None
    date: Date | None
    site_name: str | None
    authority: float | None
    rerank_score: float | None
    snippet: str | None


class AnnouncementSearchStatus(StrEnum):
    """Search-provider outcome of an announcement-evidence query."""

    DISABLED = "disabled"
    FAILED = "failed"
    USED = "used"
    NO_HITS = "no_hits"


@dataclass(frozen=True)
class AnnouncementEvidence:
    """Result of web search -> CNINFO announcement -> cached PDF excerpt."""

    ok: bool
    secid: SecID
    name: str | None
    query: str
    metric_keyword: str
    start_date: Date | None
    end_date: Date | None
    search_query: str
    search_status: AnnouncementSearchStatus
    search_warning: str
    web_hits: list[AnnouncementSearchHit]
    tried_keywords: list[str]
    announcements: list[StockAnnouncementRecord]
    num_announcements_returned: int
    note: str = ""


@dataclass(frozen=True)
class FinancialIndicators:
    ok: bool
    secid: SecID
    name: str | None
    unit: str
    num_rows: int
    rows: list[FinancialIndicatorRow]
    has_more: bool = False


@dataclass(frozen=True)
class CompanyProfile:
    """Basic company/industry classification from EastMoney F10."""

    ok: bool
    source: str
    secid: SecID
    name: str | None
    em2016: str | None
    industry_csrc: str | None
    board_name_level: str | None
    listing_date: Date | None


@dataclass(frozen=True)
class EquityStructure:
    """Latest share-structure row from EastMoney RPT_F10_EH_EQUITY."""

    ok: bool
    source: str
    secid: SecID
    end_date: Date | None
    change_reason: str | None
    total_shares: float | None
    total_a_shares: float | None
    listed_a_shares: float | None
    h_free_shares: float | None


@dataclass(frozen=True, slots=True)
class FinancialStatement:
    """One financial statement (income, balance or cashflow) for one stock."""

    ok: bool
    secid: SecID
    name: str | None
    statement: StatementKind
    unit: str
    num_rows: int
    rows: list[_StatementRow]
    has_more: bool = False


@dataclass(frozen=True, slots=True)
class ForecastYear:
    year: int
    eps: float | None
    pe: float | None


@dataclass(frozen=True, slots=True)
class ResearchForecast:
    this_year: ForecastYear
    next_year: ForecastYear
    year_after: ForecastYear


@dataclass(frozen=True, slots=True)
class ResearchReportRecord:
    """One research-report row mapped from EastMoney's report API.

    ``report_info_code`` is EastMoney's ``infoCode`` used for the PDF URL;
    ``rating_change_code`` is its numeric ``ratingChange`` code.
    """

    date: Date | None
    title: str | None
    org: str | None
    rating: str | None
    previous_rating: str | None
    rating_change: str | None
    rating_change_code: int | None
    researcher: str | None
    industry: str | None
    forecast: ResearchForecast
    pdf_url: str | None
    report_info_code: str | None


@dataclass(frozen=True)
class ResearchReport:
    ok: bool
    secid: SecID
    name: str | None
    num_days: int | None
    num_reports_all: int | None
    num_reports: int
    reports: list[ResearchReportRecord]
    has_more: bool = False


@dataclass(frozen=True, slots=True)
class ConsensusForecastYear:
    """One fiscal year of sell-side consensus estimates."""

    year: int
    num_institutions: int | None
    eps_min: float | None
    eps_mean: float | None
    eps_max: float | None
    eps_industry_avg: float | None
    net_profit_min_cny: float | None
    net_profit_mean_cny: float | None
    net_profit_max_cny: float | None
    net_profit_industry_avg_cny: float | None


class ConsensusCoverageStatus(StrEnum):
    """Whether the consensus source has a usable institutional forecast table."""

    COVERED = "covered"
    NO_COVERAGE = "no_coverage"


@dataclass(frozen=True)
class ConsensusForecast:
    """Institutional consensus estimates by fiscal year."""

    ok: bool
    secid: SecID
    name: str | None
    source: str
    num_forecasts: int
    forecasts: list[ConsensusForecastYear]
    note: str = ""
    as_of: Date | None = None
    num_lookback_months: int | None = None
    coverage_status: ConsensusCoverageStatus = ConsensusCoverageStatus.COVERED


@dataclass(frozen=True, slots=True)
class StockFundFlowPoint:
    date: Date
    close: float | None
    change_ratio: float | None
    main_net_inflow: float | None
    main_net_inflow_text: str
    main_net_ratio: float | None
    super_large_net: float | None
    super_large_net_ratio: float | None
    large_net: float | None
    large_net_ratio: float | None
    medium_net: float | None
    medium_net_ratio: float | None
    small_net: float | None
    small_net_ratio: float | None


@dataclass(frozen=True)
class StockFundFlow:
    ok: bool
    secid: SecID
    name: str | None
    num_points: int
    main_net_inflow_sum: float
    main_net_inflow_sum_text: str
    points: list[StockFundFlowPoint]


@dataclass(frozen=True)
class FundFlow:
    """Unified market/sector capital-flow result; ``flows`` type depends on ``scope``.

    ``scope=market`` returns ``FundFlowRecord``, ``sector`` returns ``SectorFlowRecord``.
    """

    ok: bool
    scope: FundFlowScope
    num_flows: int
    flows: Sequence[FundFlowRecord | SectorFlowRecord]
    num_flows_total: int | None = None
    has_more: bool = False


@dataclass(frozen=True, slots=True)
class ShareholderCountRecord:
    """One reporting-period shareholder-count observation."""

    end_date: Date | None
    prev_end_date: Date | None
    num_shareholders: int | None
    num_shareholders_prev: int | None
    num_shareholders_changed: int | None
    holder_change_ratio: float | None
    price_change_ratio: float | None
    avg_market_cap: float | None
    avg_market_cap_text: str
    avg_hold_shares: float | None
    total_market_cap: float | None
    total_market_cap_text: str
    total_a_shares: int | None
    notice_date: Date | None
    share_change_reason: str | None


@dataclass(frozen=True, slots=True)
class ShareholderCountHistory:
    """Shareholder-count history ordered newest first."""

    ok: bool
    secid: SecID
    name: str | None
    num_records: int
    records: list[ShareholderCountRecord]
    has_more: bool = False
    note: str = ""


@dataclass(frozen=True, slots=True)
class DividendRecord:
    """One dividend/bonus/transfer plan record for a reporting period."""

    report_date: Date | None
    progress: str | None
    plan: str | None
    cash_dividend_per_10: float | None
    dividend_yield: float | None
    bonus_per_10: float | None
    transfer_per_10: float | None
    record_date: Date | None
    ex_dividend_date: Date | None
    notice_date: Date | None
    eps: float | None
    bps: float | None
    net_profit_yoy: float | None
    status: DividendStatus | None = None


@dataclass(frozen=True, slots=True)
class DividendHistory:
    """Dividend plan history ordered newest first."""

    ok: bool
    secid: SecID
    name: str | None
    num_records: int
    records: list[DividendRecord]
    has_more: bool = False


@dataclass(frozen=True, slots=True)
class RestrictedReleaseRecord:
    """One restricted-share unlock event."""

    free_date: Date | None
    free_shares: int | None
    free_shares_text: str
    lift_market_cap: float | None
    lift_market_cap_text: str
    share_type: str | None
    num_shareholders: int | None
    float_ratio: float | None
    total_ratio: float | None
    return_before_20d: float | None
    return_after_20d: float | None


@dataclass(frozen=True, slots=True)
class RestrictedReleaseSchedule:
    """Restricted-share unlock schedule ordered newest first."""

    ok: bool
    secid: SecID
    name: str | None
    num_records: int
    records: list[RestrictedReleaseRecord]
    has_more: bool = False


@dataclass(frozen=True)
class StockEvents:
    """Unified event/disclosure result; ``events`` type depends on ``kind``."""

    ok: bool
    secid: SecID
    name: str | None
    kind: StockEventKind
    num_events: int
    events: Sequence[ShareholderCountRecord | DividendRecord | RestrictedReleaseRecord]
    has_more: bool = False
    note: str = ""


@dataclass(frozen=True, slots=True)
class BoardStockRecord:
    stock_code: StockCode | None
    name: str | None
    price: float | None
    change_ratio: float | None
    volume_lots: int | None
    amount: float | None
    amount_text: str
    turnover_rate: float | None
    pe: float | None
    pb: float | None
    total_market_cap: float | None
    total_market_cap_text: str
    float_market_cap: float | None
    float_market_cap_text: str
    main_net_inflow: float | None
    main_net_inflow_text: str


@dataclass(frozen=True)
class BoardStocks:
    ok: bool
    secid: SecID
    num_stocks: int
    stocks: list[BoardStockRecord]
    board_name: str | None = None
    num_stocks_total: int | None = None
    has_more: bool = False


@dataclass(frozen=True, slots=True)
class LimitUpStockRecord:
    stock_code: StockCode | None
    name: str | None
    price: float | None
    change_ratio: float | None
    amount: float | None
    amount_text: str
    turnover_rate: float | None
    num_consecutive_boards: int | None
    first_seal_time: Time | None
    last_seal_time: Time | None
    seal_amount: float | None
    seal_amount_text: str
    num_opens: int | None
    float_market_cap: float | None
    float_market_cap_text: str
    industry: str | None
    num_limit_up_days: int | None
    num_limit_ups: int | None


@dataclass(frozen=True)
class LimitUpPool:
    ok: bool
    date: Date
    num_stocks: int
    stocks: list[LimitUpStockRecord]
    has_more: bool = False
    note: str = ""


_StatementRow = IncomeStatementRow | BalanceSheetRow | CashflowStatementRow

type FinancialRow = (
    FinancialSummaryRow
    | IncomeStatementRow
    | BalanceSheetRow
    | CashflowStatementRow
    | BalanceSheetDetailRow
    | FinancialIndicatorRow
)
type FinancialSnapshot = FinancialReport | BalanceDetail | FinancialIndicators
