"""astock_analysis MCP server (stdio transport).

The data plane lives in the ``golden_duckie`` package; this file is the whole
MCP surface: tool names, titles, annotations, schema constraints, the
error/result adapter and the transport bootstrap.
"""

import asyncio
import logging
from datetime import date as Date
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from golden_duckie.astock_analysis.models import (
    BetaProfile,
    BetaShrinkage,
    BetaWeighting,
    ChartOutput,
    ChartTheme,
    CrossSource,
)
from golden_duckie.astock_analysis.presenters.responses import (
    AHShareSnapshotView,
    ArithmeticEvaluationView,
    BetaEstimateView,
    BetaHistoryView,
    CapitalReturnView,
    CapitalSensitivityView,
    CrossValidationView,
    FinancialReviewBatchView,
    FinancialReviewView,
    ForecastComparisonView,
    ImpliedERPView,
    ImpliedExpectationsView,
    IndicatorAnalysisView,
    LevelDistanceView,
    MarketCapVerificationView,
    NormalizedEarningsView,
    PerformanceComparisonView,
    QualityScreenBatchView,
    QualityScreenView,
    ResearchForecastAggregateView,
    ScenarioValuationView,
    TerminalValueView,
    ValuationRatiosVerificationView,
    WindowStatsView,
)
from golden_duckie.astock_data.models import (
    FiscalQuarter,
)
from golden_duckie.core.types import Adjust, Period, SecID
from golden_duckie.interfaces.mcp import (
    LOCAL_READ_ONLY,
    READ_ONLY,
    WRITE_LOCAL,
    JsonInteger,
    JsonNumber,
    McpToolAdapter,
    http_state_lifespan,
    serve_stdio,
)
from golden_duckie.workflows import (
    capital,
    consensus,
    cyclical,
    market,
    screening,
    technical,
    valuation,
)
from golden_duckie.workflows.visualize import render_chart

log = logging.getLogger("astock_analysis")

INSTRUCTIONS = (
    "Single-stock analysis over A-shares: (1) technical analysis over K-line "
    "data previously synced by the astock_data server — stock_analyze_indicators returns "
    "MA/MACD/RSI/ATR/BOLL/ADX/KDJ/MFI/OBV/SuperTrend snapshots, rule-based "
    "signals and a Chinese markdown report; market_render_kline_chart writes an "
    "interactive candlestick + volume + MACD page; stock_get_window_stats, "
    "stock_get_level_distance and market_compare_performance cover window returns, drawdown, "
    "distance to price levels and relative strength; (2) single-stock "
    "fundamentals — stock_compute_terminal_value / "
    "stock_compute_implied_expectations (Gordon terminal PE and reverse-engineered "
    "expectations), stock_compute_normalized_earnings (cyclical-stock normalized "
    "profit, normalized PE and dividend-yield trap screen with profit scenarios), "
    "stock_screen_quality / "
    "stock_screen_quality_batch (7-metric de-risking screen with local TTL "
    "financial snapshot cache), stock_review_financial_report / "
    "stock_review_financial_reports_batch (earnings-season consistency, discipline "
    "checks, anomalies and trend), stock_compute_roic_wacc (TTM NOPAT/ROIC plus a current-snapshot "
    "CAPM WACC for ROIC-WACC spreads and sensitivity; not a terminal-value "
    "discount rate), "
    "stock_compute_capital_return_sensitivity (Beta/ERP/Rf/debt-cost stress matrix), "
    "stock_estimate_equity_beta "
    "(A-share beta with auto frequency/window, HAC SE, Huber check and shrinkage), "
    "stock_get_beta_history (rolling beta history and stability diagnostics), "
    "stock_get_ah_share_snapshot (FX-adjusted A/H premium, split A/H market cap), and "
    "market_compute_implied_erp (CSI 300 earnings yield minus CN 10Y as a market-implied "
    "ERP proxy), and stock_compare_consensus_forecasts (same-window Tonghuashun F10 vs "
    "EastMoney research-report consensus vs point-in-time local financial actuals; "
    "stock_aggregate_research_forecasts exposes the EastMoney-only aggregation). "
    "Single-stock valuation checks: stock_verify_market_cap, "
    "stock_verify_valuation_ratios, stock_cross_validate_field and "
    "stock_compute_scenario_valuation; eval_arithmetic_expr is the deterministic "
    "four-operation calculator. Never compute any of these by hand. "
    "Call astock_data.market_sync_kline first for technical tools."
)

SECID = Annotated[
    SecID,
    Field(
        description=(
            "Explicit secid with locally stored data, e.g. 1.601899. Resolve "
            "bare codes/names with astock_data.market_search_instrument first."
        ),
    ),
]
PERIOD = Annotated[
    Period,
    Field(description="Bar period: daily, weekly, monthly, or 5min/15min/30min/60min."),
]
ADJUST = Annotated[
    Adjust,
    Field(description="Price adjustment: forward, backward or none."),
]
_WINDOW_START = Annotated[
    Date | None,
    Field(description="Window start, ISO YYYY-MM-DD (Asia/Shanghai trading date)."),
]
_WINDOW_END = Annotated[
    Date | None,
    Field(description="Window end, inclusive, ISO YYYY-MM-DD."),
]
_WINDOW_BARS = Annotated[
    JsonInteger | None,
    Field(
        ge=2,
        description="Use the last N bars instead of start/end. Give exactly one of the two.",
    ),
]


server = MCPServer(
    name="astock_analysis",
    title="A-share single-stock analysis",
    version="1.0.0",
    instructions=INSTRUCTIONS,
    lifespan=http_state_lifespan,
)


# ---- MCP adapter -----------------------------------------------------------


_adapter = McpToolAdapter(server, log)
tool = _adapter.tool


# ---- tools -----------------------------------------------------------------


@tool(
    title="Indicator snapshot and signals",
    description=(
        "Run TA-Lib indicators on a stored dataset and return the latest "
        "snapshot, rule-based signals, the last 10 bars and a Chinese markdown "
        "report. Needs at least 60 bars."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_analyze_indicators(
    secid: SECID,
    period: PERIOD = Period.DAILY,
    adjust: ADJUST = Adjust.FORWARD,
    tail: Annotated[
        JsonInteger,
        Field(ge=0, description="Analyse only the last N bars; 0 means all bars."),
    ] = 0,
) -> IndicatorAnalysisView:
    return await technical.analyze_indicators(secid, period, adjust, tail)


@tool(
    title="Render candlestick chart",
    description=(
        "Write a standalone HTML chart with candle, volume and MACD(12,26,9) "
        "panes sharing one time axis, BOLL-M upper/middle/lower bands on the "
        "candle pane and a crosshair, and return its path. The page loads "
        "Lightweight Charts from a CDN, so opening it needs internet."
    ),
    annotations=WRITE_LOCAL,
)
async def market_render_kline_chart(
    secid: SECID,
    period: PERIOD = Period.DAILY,
    adjust: ADJUST = Adjust.FORWARD,
    tail: Annotated[
        JsonInteger,
        Field(ge=2, le=5000, description="Bars to draw (last N)."),
    ] = 250,
    theme: Annotated[ChartTheme, Field(description="dark or light.")] = ChartTheme.DARK,
    show_volume: Annotated[bool, Field(description="Draw the volume pane.")] = True,
    show_macd: Annotated[bool, Field(description="Draw the MACD pane.")] = True,
    output: Annotated[
        Path | None,
        Field(description="Optional HTML path; defaults to <project>/data/charts/."),
    ] = None,
) -> ChartOutput:
    return await asyncio.to_thread(
        render_chart,
        secid,
        period,
        adjust,
        tail,
        dark=ChartTheme(theme) is ChartTheme.DARK,
        show_volume=show_volume,
        show_macd=show_macd,
        output=output,
    )


@tool(
    title="Window statistics",
    description=(
        "Arithmetic of any stored price window: return %, start/end closes, "
        "window high/low with dates, range %, distance from the extremes, max "
        "drawdown, max run-up, per-bar volatility, num bars, average and "
        "total volume/amount/turnover, plus a Chinese markdown report."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_get_window_stats(
    secid: SECID,
    period: PERIOD = Period.DAILY,
    adjust: ADJUST = Adjust.FORWARD,
    start: _WINDOW_START = None,
    end: _WINDOW_END = None,
    bars: _WINDOW_BARS = None,
) -> WindowStatsView:
    return await technical.get_kline_window_stats(secid, period, adjust, start, end, bars)


@tool(
    title="Distance to price levels",
    description=(
        "Measure a reference price against any set of price levels: percentage "
        "distance, direction, distance in ATR14 multiples and the nearest level "
        "above and below. price defaults to the latest stored close; pass an "
        "intraday price from astock_data market_get_quote to measure from it."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_get_level_distance(
    secid: SECID,
    levels: Annotated[
        list[JsonNumber],
        Field(
            min_length=1,
            max_length=30,
            description="Price levels to measure, e.g. [18.5, 20, 22.4].",
        ),
    ],
    price: Annotated[
        JsonNumber | None,
        Field(gt=0, description="Reference price; omit for the latest close."),
    ] = None,
    period: PERIOD = Period.DAILY,
    adjust: ADJUST = Adjust.FORWARD,
) -> LevelDistanceView:
    return await technical.get_price_level_distance(secid, levels, price, period, adjust)


@tool(
    title="Relative performance",
    description=(
        "Window return of 2-8 instruments with excess return versus the first "
        "secid (the benchmark), the best/worst performer and the spread, plus "
        "per-instrument bar and date counts so misaligned windows are visible."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def market_compare_performance(
    secids: Annotated[
        list[SECID],
        Field(
            min_length=2,
            max_length=8,
            description="Explicit secids; the first is the benchmark.",
        ),
    ],
    period: PERIOD = Period.DAILY,
    adjust: ADJUST = Adjust.FORWARD,
    start: _WINDOW_START = None,
    end: _WINDOW_END = None,
    bars: _WINDOW_BARS = None,
) -> PerformanceComparisonView:

    return await technical.compare_relative_performance(secids, period, adjust, start, end, bars)


# ---- single-stock fundamentals: valuation, quality screen, report review ---


@tool(
    title="Terminal value PE",
    description=(
        "Gordon perpetual-growth terminal PE: (1 - g/ROIC) / (r - g) with float "
        "arithmetic. discount_rate is an explicit valuation assumption (policy "
        "default r=8%, range 6.5%-9.5% per the astock_analysis skill), not CAPM "
        "WACC; do not pass stock_compute_roic_wacc.wacc directly as terminal r. "
        "Flags spread r-g below 5pp as directional-only, rejects r <= g or "
        "g >= ROIC, and warns when perpetual growth exceeds 5%. Discrete risks "
        "belong in a separate scenario, not in r."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_compute_terminal_value(
    eps: Annotated[JsonNumber, Field(ge=0, description="Current or normalized EPS.")],
    roic: Annotated[
        JsonNumber, Field(gt=0, description="Steady-state incremental ROIC, e.g. 0.15.")
    ],
    growth: Annotated[
        JsonNumber, Field(ge=0, lt=1, description="Perpetual nominal growth g, e.g. 0.02.")
    ],
    discount_rate: Annotated[
        JsonNumber,
        Field(
            gt=0,
            lt=1,
            description=(
                "Explicit valuation discount rate r as a decimal ratio, e.g. 0.08 "
                "(policy default 8%, range 6.5%-9.5%); not CAPM WACC; same currency as g."
            ),
        ),
    ],
    price: Annotated[
        JsonNumber | None, Field(gt=0, description="Current price for upside; optional.")
    ] = None,
    currency: Annotated[str, Field(description="Currency label, e.g. CNY.")] = "CNY",
) -> TerminalValueView:
    return await valuation.compute_terminal_value(eps, roic, growth, discount_rate, price, currency)


@tool(
    title="Implied expectations",
    description=(
        "Reverse what the current price implies: perpetual growth g under the "
        "Gordon model, exit PE implied by an explicit EPS growth rate over "
        "years, and EPS CAGR implied by a given exit PE. discount_rate is an "
        "explicit valuation assumption (policy default r=8%, range 6.5%-9.5% per "
        "the astock_analysis skill), not CAPM WACC; do not pass "
        "stock_compute_roic_wacc.wacc directly as terminal r."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_compute_implied_expectations(
    price: Annotated[JsonNumber, Field(gt=0, description="Current share price.")],
    eps: Annotated[JsonNumber, Field(description="Current or normalized EPS.")],
    discount_rate: Annotated[
        JsonNumber,
        Field(
            gt=0,
            lt=1,
            description=(
                "Explicit valuation discount rate r as a decimal ratio, e.g. 0.08 "
                "(policy default 8%, range 6.5%-9.5%); not CAPM WACC."
            ),
        ),
    ],
    roic: Annotated[
        JsonNumber | None,
        Field(gt=0, description="Steady-state ROIC for perpetual-g reverse; omit to skip it."),
    ] = None,
    years: Annotated[JsonInteger, Field(ge=1, le=30, description="Forecast horizon in years.")] = 3,
    explicit_growth: Annotated[
        JsonNumber | None,
        Field(gt=-1, description="Explicit-phase EPS CAGR for implied exit PE; optional."),
    ] = None,
    exit_pe: Annotated[
        JsonNumber | None,
        Field(gt=0, description="Expected exit PE for implied EPS CAGR; optional."),
    ] = None,
    currency: Annotated[str, Field(description="Currency label.")] = "CNY",
) -> ImpliedExpectationsView:
    return await valuation.compute_implied_expectations(
        price, eps, discount_rate, roic, years, explicit_growth, exit_pe, currency
    )


@tool(
    title="Cyclical normalized earnings",
    description=(
        "Cyclical-stock normalized-earnings analysis from fetched annual "
        "financials, dividends and the current quote. Computes the N-year "
        "average 归母净利润 (default 5y, >=3 annual reports required), normalized "
        "EPS/PE, latest-annual and TTM PE, historical payout ratio from "
        "implemented dividends grouped by fiscal year, trailing 12-month "
        "dividend yield, normalized dividend yield, cumulative/normalized free "
        "cash flow (OCF - capex) and OCF/net-profit conversion. Always returns "
        "a profit-scenario table (latest annual, TTM, historical min/median/"
        "mean/max and optional custom profit levels) with PE, DPS and dividend "
        "yield at the adopted payout ratio; flags the cyclical low-PE trap "
        "(TTM PE far below normalized PE) and high-dividend-yield trap (current "
        "yield far above normalized yield). Empty payout_ratio uses the window's "
        "aggregate historical payout; pass payout_ratio to test an assumption "
        "such as 0.5. Only flags research risks; never modifies portfolio docs."
    ),
    annotations=READ_ONLY,
)
async def stock_compute_normalized_earnings(
    secid: SECID,
    num_lookback_years: Annotated[
        JsonInteger,
        Field(
            ge=3,
            le=10,
            description="Number of latest annual reports averaged for normalized profit.",
        ),
    ] = 5,
    payout_ratio: Annotated[
        JsonNumber | None,
        Field(
            ge=0,
            le=1.5,
            description=(
                "Optional payout ratio for normalized dividend (decimal, e.g. 0.5); "
                "omit to use the window's aggregate historical payout ratio."
            ),
        ),
    ] = None,
    profit_scenarios: Annotated[
        list[JsonNumber] | None,
        Field(
            max_length=20,
            description=(
                "Optional additional annual net-profit levels in CNY (e.g. "
                "[2000000000, 5000000000]) for the sensitivity table."
            ),
        ),
    ] = None,
) -> NormalizedEarningsView:
    return await cyclical.compute_normalized_earnings(
        secid,
        num_lookback_years=num_lookback_years,
        payout_ratio=payout_ratio,
        profit_scenarios=profit_scenarios,
    )


@tool(
    title="Quality de-risking screen",
    description=(
        "Run the 7-metric de-risking screen on one A-share stock using fetched "
        "annual financials, balance-sheet detail and dividend events: "
        "10y average ROE < 8% (cyclical stocks use a 5y mid-cycle average; "
        "company type comes from the stock doc frontmatter tags/folder), 5y "
        "cumulative FCF < 0, EBIT/interest < 2x, long-term gross margin < 15%, "
        "5y OCF/NI < 0.7, long-term net margin < 5%, 5y economic share growth "
        "> 20% (bonus/transfer splits are stripped out using dividend events). "
        "Equity-method holding companies get their OCF/FCF failures treated as "
        "insufficient. Financial companies (company type 金融: 银行/保险/证券) "
        "get interest coverage and gross margin marked NA instead of failing. "
        "Applies exemptions A/B/C (strategic investment phase, "
        "deliberate low margin, high-turnover thin margin with 5y avg ROE > 12%) "
        "and reports ambiguous data as insufficient rather than a failure. "
        "Uses the local TTL financial snapshot cache; never modifies portfolio docs. "
        "Pass thin_margin_model=true only after confirming the business model is "
        "membership/platform/high-turnover thin-margin."
    ),
    annotations=READ_ONLY,
)
async def stock_screen_quality(
    secid: SECID,
    thin_margin_model: Annotated[
        bool,
        Field(
            description=(
                "Qualitative half of exemption C: membership/platform/"
                "high-turnover thin-margin business model confirmed."
            )
        ),
    ] = False,
) -> QualityScreenView:
    return await screening.screen_quality_one(secid, thin_margin_model=thin_margin_model)


_BATCH_QUALITY_DESCRIPTION = (
    "Batch variant of stock_screen_quality over 1-100 A-share secids with bounded "
    "concurrency. Each stock uses the same 7-metric de-risking screen and local TTL "
    "financial snapshot cache; one stock's fetch/parse failure is isolated in its "
    "own item instead of aborting the whole batch. Returns one item per requested "
    "secid plus a compact markdown summary."
)


@tool(
    title="Batch quality de-risking screen",
    description=_BATCH_QUALITY_DESCRIPTION,
    annotations=READ_ONLY,
)
async def stock_screen_quality_batch(
    secids: Annotated[
        list[SECID],
        Field(
            min_length=1,
            max_length=100,
            description="A-share secids to screen, e.g. ['1.600941', '0.000651'].",
        ),
    ],
    thin_margin_model: Annotated[
        bool,
        Field(
            description=(
                "Qualitative half of exemption C applied to every stock: "
                "membership/platform/high-turnover thin-margin business model confirmed."
            )
        ),
    ] = False,
    max_num_concurrent_tasks: Annotated[
        JsonInteger,
        Field(ge=1, le=16, description="Maximum concurrent stock screens."),
    ] = 4,
) -> QualityScreenBatchView:
    return await screening.screen_quality_batch(
        secids,
        thin_margin_model=thin_margin_model,
        max_num_concurrent_tasks=max_num_concurrent_tasks,
    )


_REVIEW_DESCRIPTION = (
    "Review one periodic report of an A-share stock (latest by default or an "
    "explicit FiscalQuarter): data consistency (summary vs "
    "income statement, recomputed gross margin, YoY fields vs self-computed, "
    "balance identity, debt ratio, OCF per share), discipline checks (OCF/net "
    "profit, non-recurring share, cash collection ratio, receivables/inventory "
    "vs revenue growth, gross margin YoY, leverage/liquidity), anomaly flags, "
    "a recent 5-period trend table and a tracking-log draft. Financial "
    "companies (company type 金融: 银行/保险/证券) and equity-method holding "
    "companies (net profit > revenue) degrade to "
    "not-applicable instead of false alarms. Fetch-only; never writes files."
)


@tool(
    title="Earnings-season report review",
    description=_REVIEW_DESCRIPTION,
    annotations=READ_ONLY,
)
async def stock_review_financial_report(
    secid: SECID,
    periods: Annotated[
        JsonInteger,
        Field(ge=4, le=40, description="Financial periods to fetch (>=8 keeps 5 trend periods)."),
    ] = 8,
    period: Annotated[
        FiscalQuarter | None,
        Field(
            description=(
                "Optional FiscalQuarter object (year + quarter 1-4, e.g. "
                "{'year': 2025, 'quarter': 4} for the annual report); "
                "default = latest period."
            )
        ),
    ] = None,
) -> FinancialReviewView:
    return await screening.review_financial_report(secid, periods=periods, period=period)


@tool(
    title="Batch earnings-season report review",
    description=(
        _REVIEW_DESCRIPTION
        + " Batch variant: pass a list of secids; per-stock failures are isolated into items="
        "with total/succeeded/failed counts and a batch markdown summary."
    ),
    annotations=READ_ONLY,
)
async def stock_review_financial_reports_batch(
    secids: Annotated[
        list[SECID],
        Field(
            min_length=1,
            max_length=100,
            description="A-share secids, e.g. ['1.601899', '0.002594'].",
        ),
    ],
    periods: Annotated[
        JsonInteger,
        Field(ge=4, le=40, description="Financial periods to fetch per stock."),
    ] = 8,
    period: Annotated[
        FiscalQuarter | None,
        Field(description="Optional FiscalQuarter applied to every stock."),
    ] = None,
    max_num_concurrent_tasks: Annotated[
        JsonInteger,
        Field(ge=1, le=16, description="Maximum concurrent stock reviews."),
    ] = 4,
) -> FinancialReviewBatchView:
    return await screening.review_financial_reports_batch(
        secids,
        periods=periods,
        period=period,
        max_num_concurrent_tasks=max_num_concurrent_tasks,
    )


@tool(
    title="NOPAT / ROIC / WACC",
    description=(
        "Compute TTM NOPAT and ROIC from EastMoney F10 income/balance detail "
        "for a non-financial A-share, plus CAPM WACC. By default NOPAT uses a "
        "core EBIT that adds back finance expense and strips investment income, "
        "fair-value changes, other income and asset-disposal gains; it falls "
        "back to operating_profit + finance_expense with warnings when those "
        "fields are missing. ROIC uses average invested capital "
        "(total equity + interest-bearing debt - cash), with the latest annual "
        "and 5-year normalized ROIC as cross-checks. WACC uses equity market "
        "cap, book interest-bearing debt, CN 10Y risk-free rate, configured "
        "China ERP and either a supplied beta or the A-share beta estimator "
        "(stock_estimate_equity_beta: AUTO frequency/window, default daily 252 vs "
        "1.000300, Blume adjusted). Cost of debt defaults to annual interest "
        "expense / average interest-bearing debt, then Rf + 1.5%. For A+H "
        "stocks, equity market cap is split by A/H share structure and HKD/CNY "
        "rate fetched from EastMoney with Yahoo spot fallback; on failure it "
        "falls back to the quote total market cap with a warning. WACC is a "
        "current-market CAPM snapshot for ROIC-WACC spreads and sensitivity "
        "analysis; it is not automatically used as the terminal-value "
        "discount_rate, and low-beta/low-R2 estimates can produce very low WACC. "
        "Financial institutions return not_applicable."
    ),
    annotations=READ_ONLY,
)
async def stock_compute_roic_wacc(
    secid: SECID,
    periods: Annotated[
        JsonInteger,
        Field(ge=4, le=40, description="Financial periods to fetch for statements."),
    ] = 20,
    beta: Annotated[
        JsonNumber | None,
        Field(
            ge=-3,
            le=5,
            description="Equity beta; omit to estimate via stock_estimate_equity_beta.",
        ),
    ] = None,
    equity_risk_premium: Annotated[
        JsonNumber | None,
        Field(
            ge=0,
            le=0.2,
            description=(
                "China equity risk premium as a decimal ratio; omit for configured default."
            ),
        ),
    ] = None,
    risk_free: Annotated[
        JsonNumber | None,
        Field(
            ge=0,
            le=0.2,
            description="Risk-free rate as a decimal ratio; omit to fetch CN 10Y.",
        ),
    ] = None,
    cost_of_debt: Annotated[
        JsonNumber | None,
        Field(
            ge=0,
            le=0.3,
            description="Pre-tax cost of debt as a decimal ratio; omit to estimate.",
        ),
    ] = None,
    beta_weighting: Annotated[
        BetaWeighting,
        Field(description="Beta observation weighting when beta is omitted: equal or ewma."),
    ] = BetaWeighting.EQUAL,
    ewma_half_life: Annotated[
        JsonNumber,
        Field(ge=1, le=1000, description="EWMA half-life in bars for beta estimation."),
    ] = 63.0,
    beta_shrinkage: Annotated[
        BetaShrinkage,
        Field(description="Beta shrinkage method when beta is omitted."),
    ] = BetaShrinkage.AUTO,
    industry_prior_beta: Annotated[
        JsonNumber | None,
        Field(ge=-2, le=5, description="Industry mean beta prior when using industry Bayes."),
    ] = None,
    prior_variance: Annotated[
        JsonNumber,
        Field(gt=0, le=2, description="Prior variance for Bayesian beta shrinkage."),
    ] = 0.25,
    beta_profile: Annotated[
        BetaProfile,
        Field(description="Beta preset: standard or long_term (daily252 + EWMA + industry_bayes)."),
    ] = BetaProfile.STANDARD,
) -> CapitalReturnView:
    return await capital.compute_roic_wacc(
        secid,
        periods=periods,
        beta=beta,
        equity_risk_premium=equity_risk_premium,
        risk_free=risk_free,
        cost_of_debt=cost_of_debt,
        beta_weighting=beta_weighting,
        ewma_half_life=ewma_half_life,
        beta_shrinkage=beta_shrinkage,
        industry_prior_beta=industry_prior_beta,
        prior_variance=prior_variance,
        beta_profile=beta_profile,
    )


@tool(
    title="ROIC / WACC sensitivity matrix",
    description=(
        "Build a deterministic ROIC/WACC sensitivity table for one A-share stock "
        "using the same statement, quote, A+H market-cap, risk-free rate and beta "
        "inputs as stock_compute_roic_wacc. Scenarios vary one driver at a time: Beta "
        "±0.1/±0.2 (floored at 0), China ERP 5.1/5.5/6.0%, CN 10Y Rf ±25/50bp, "
        "and pre-tax cost of debt ±50/100bp when debt exists. Each row reports "
        "cost of equity, WACC and ROIC-minus-WACC spreads against TTM, latest "
        "annual and 5-year normalized ROIC. Financial institutions return "
        "not_applicable. This is a valuation/background stress test, not a price "
        "trigger or position-sizing rule. Uses the local TTL financial snapshot cache."
    ),
    annotations=READ_ONLY,
)
async def stock_compute_capital_return_sensitivity(
    secid: SECID,
    periods: Annotated[
        JsonInteger,
        Field(ge=4, le=40, description="Financial periods to fetch for statements."),
    ] = 20,
    beta: Annotated[
        JsonNumber | None,
        Field(
            ge=-3,
            le=5,
            description="Equity beta; omit to estimate via stock_estimate_equity_beta.",
        ),
    ] = None,
    equity_risk_premium: Annotated[
        JsonNumber | None,
        Field(
            ge=0,
            le=0.2,
            description=(
                "China equity risk premium as a decimal ratio; omit for configured default."
            ),
        ),
    ] = None,
    risk_free: Annotated[
        JsonNumber | None,
        Field(
            ge=0,
            le=0.2,
            description="Risk-free rate as a decimal ratio; omit to fetch CN 10Y.",
        ),
    ] = None,
    cost_of_debt: Annotated[
        JsonNumber | None,
        Field(
            ge=0,
            le=0.3,
            description="Pre-tax cost of debt as a decimal ratio; omit to estimate.",
        ),
    ] = None,
    beta_weighting: Annotated[
        BetaWeighting,
        Field(description="Beta observation weighting when beta is omitted: equal or ewma."),
    ] = BetaWeighting.EQUAL,
    ewma_half_life: Annotated[
        JsonNumber,
        Field(ge=1, le=1000, description="EWMA half-life in bars for beta estimation."),
    ] = 63.0,
    beta_shrinkage: Annotated[
        BetaShrinkage,
        Field(description="Beta shrinkage method when beta is omitted."),
    ] = BetaShrinkage.AUTO,
    industry_prior_beta: Annotated[
        JsonNumber | None,
        Field(ge=-2, le=5, description="Industry mean beta prior when using industry Bayes."),
    ] = None,
    prior_variance: Annotated[
        JsonNumber,
        Field(gt=0, le=2, description="Prior variance for Bayesian beta shrinkage."),
    ] = 0.25,
    beta_profile: Annotated[
        BetaProfile,
        Field(description="Beta preset: standard or long_term (daily252 + EWMA + industry_bayes)."),
    ] = BetaProfile.STANDARD,
) -> CapitalSensitivityView:
    return await capital.compute_capital_return_sensitivity(
        secid,
        periods=periods,
        beta=beta,
        equity_risk_premium=equity_risk_premium,
        risk_free=risk_free,
        cost_of_debt=cost_of_debt,
        beta_weighting=beta_weighting,
        ewma_half_life=ewma_half_life,
        beta_shrinkage=beta_shrinkage,
        industry_prior_beta=industry_prior_beta,
        prior_variance=prior_variance,
        beta_profile=beta_profile,
    )


@tool(
    title="A-share equity beta estimator",
    description=(
        "Estimate an A-share equity beta from local daily K-lines with an "
        "A-share-aware workflow: auto frequency/window (daily 252 for liquid "
        "large/mid caps, weekly 52 when daily rows are short, zero-return ratio "
        "is high or median amount is low; monthly 36 fallback), TA-Lib rolling "
        "beta (polars_talib) on aligned price levels, optional EWMA weighting "
        "(weighting=ewma with ewma_half_life in bars), Newey-West HAC standard "
        "error and t-stat, R-squared, Huber robust beta as sensitivity, and "
        "Blume or industry-prior Bayesian shrinkage. Also reports zero-return, "
        "limit-hit/extreme-return and missing-bar diagnostics. Reads local "
        "Parquet only; sync daily K-lines first."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_estimate_equity_beta(
    secid: SECID,
    benchmark_secid: Annotated[
        SecID | None,
        Field(
            description=(
                "Benchmark secid; default 1.000300 (沪深300) for A-shares, 100.HSI for HK stocks."
            )
        ),
    ] = None,
    frequency: Annotated[
        Period | None,
        Field(description=("daily/weekly/monthly; omit for auto selection by liquidity and data.")),
    ] = None,
    window: Annotated[
        JsonInteger | None,
        Field(ge=5, le=1000, description="Rolling window in bars; omit for frequency default."),
    ] = None,
    weighting: Annotated[
        BetaWeighting,
        Field(description="equal or ewma observation weighting (default equal)."),
    ] = BetaWeighting.EQUAL,
    ewma_half_life: Annotated[
        JsonNumber,
        Field(ge=1, le=1000, description="EWMA half-life in bars (only for weighting=ewma)."),
    ] = 63.0,
    shrinkage_method: Annotated[
        BetaShrinkage,
        Field(description="auto/industry_bayes/blume/none."),
    ] = BetaShrinkage.AUTO,
    industry_prior_beta: Annotated[
        JsonNumber | None,
        Field(ge=-2, le=5, description="Industry mean beta prior; enables industry Bayes."),
    ] = None,
    prior_variance: Annotated[
        JsonNumber,
        Field(gt=0, le=2, description="Prior variance for Bayesian shrinkage (default 0.25)."),
    ] = 0.25,
    profile: Annotated[
        BetaProfile,
        Field(
            description="Preset: standard or long_term (forces daily252 + EWMA + industry_bayes)."
        ),
    ] = BetaProfile.STANDARD,
) -> BetaEstimateView:
    return await market.estimate_beta_local(
        secid,
        benchmark_secid=benchmark_secid,
        frequency=frequency,
        window=window,
        weighting=weighting,
        ewma_half_life=ewma_half_life,
        shrinkage_method=shrinkage_method,
        industry_prior_beta=industry_prior_beta,
        prior_variance=prior_variance,
        profile=profile,
    )


@tool(
    title="Rolling equity beta history",
    description=(
        "Compute rolling beta histories and stability diagnostics from local daily "
        "K-lines: daily windows (default 120 and 252), weekly window (default 52) "
        "and optional monthly window. Each series reports latest beta, min/max/mean/std, "
        "positive/negative point counts, sign flips, rolling R-squared range, latest "
        "Newey-West HAC SE/t-stat and a tail-limited point series. Also reports the "
        "daily-vs-weekly latest-beta difference. Reads local Parquet only; sync daily "
        "K-lines first. Stability diagnostics are risk-monitoring context, not triggers."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_get_beta_history(
    secid: SECID,
    benchmark_secid: Annotated[
        SecID | None,
        Field(
            description=(
                "Benchmark secid; default 1.000300 (沪深300) for A-shares, 100.HSI for HK stocks."
            )
        ),
    ] = None,
    daily_windows: Annotated[
        list[JsonInteger] | None,
        Field(description="Daily rolling windows; omit for [120, 252]."),
    ] = None,
    weekly_window: Annotated[
        JsonInteger | None,
        Field(ge=10, le=200, description="Weekly rolling window; default 52, null disables."),
    ] = 52,
    monthly_window: Annotated[
        JsonInteger | None,
        Field(ge=12, le=120, description="Optional monthly rolling window; null disables."),
    ] = None,
    tail_points: Annotated[
        JsonInteger,
        Field(
            ge=20,
            le=2000,
            description="Latest rolling points returned per series (default 250).",
        ),
    ] = 250,
) -> BetaHistoryView:
    return await market.get_beta_history(
        secid,
        benchmark_secid=benchmark_secid,
        daily_windows=daily_windows,
        weekly_window=weekly_window,
        monthly_window=monthly_window,
        tail_points=tail_points,
    )


@tool(
    title="A/H dual-listed share snapshot",
    description=(
        "Read the stock doc frontmatter for the A-share secid (optional hk_secid "
        "and A+H tag) and fetch both A-share and H-share quotes, HKD/CNY rate, "
        "and the A/H share split. Reports raw and FX-adjusted A/H premium, "
        "H-share CNY price, and split A/H/combined market cap; reference only, "
        "it does not enter portfolio valuation or triggers."
    ),
    annotations=READ_ONLY,
)
async def stock_get_ah_share_snapshot(secid: SECID) -> AHShareSnapshotView:
    return await market.get_ah_share_snapshot(secid)


@tool(
    title="Market-implied ERP reference",
    description=(
        "Compute a market-implied China ERP proxy: CSI index trailing earnings "
        "yield (1 / PE_TTM) minus CN 10Y government yield. Compares it with "
        "the configured static ERP baseline (China ERP setting) and optionally "
        "returns a daily history when start_date is supplied. This is an "
        "observable cross-check, not a replacement for the configured ERP."
    ),
    annotations=READ_ONLY,
)
async def market_compute_implied_erp(
    index_code: Annotated[
        str,
        Field(
            pattern=r"^[0-9A-Za-z]{6}$",
            description="CSI index code with official PE history, default 000300.",
        ),
    ] = "000300",
    start_date: Annotated[
        Date | None,
        Field(description=("Optional earliest date for a daily history; omit for latest only.")),
    ] = None,
    end_date: Annotated[
        Date | None,
        Field(description="Optional latest date; omit for today."),
    ] = None,
) -> ImpliedERPView:
    return await market.compute_implied_erp(index_code, start_date, end_date)


@tool(
    title="Aggregate stock research forecasts",
    description=(
        "Aggregate EastMoney individual-stock research-report EPS forecasts by "
        "fiscal year on a fixed time window: keep reports dated within "
        "[as_of - num_lookback_months, as_of], deduplicate to the latest report per "
        "institution and fiscal year, and return institution count, mean, median, "
        "min, max and latest report date. Use as_of to align the window with a "
        "consensus page cutoff; omitting it uses today's Beijing date."
    ),
    annotations=READ_ONLY,
)
async def stock_aggregate_research_forecasts(
    secid: SECID,
    as_of: Annotated[
        Date | None,
        Field(
            description=("Inclusive cutoff date (Beijing) for report selection; omit to use today.")
        ),
    ] = None,
    num_lookback_months: Annotated[
        JsonInteger,
        Field(ge=1, le=120, description="Calendar-month lookback window (default 6)."),
    ] = 6,
) -> ResearchForecastAggregateView:
    return await consensus.aggregate_research_forecasts(
        secid, as_of=as_of, num_lookback_months=num_lookback_months
    )


@tool(
    title="Cross-validate stock consensus forecasts",
    description=(
        "Same-basis cross-validation of Tonghuashun F10 consensus, EastMoney "
        "research-report consensus and local data. Time alignment: uses the Tonghuashun "
        "page's explicit as_of date and lookback window (usually 6 months) to "
        "filter EastMoney reports, deduplicates latest report per institution and "
        "fiscal year, and selects local financial summaries point-in-time with "
        "notice_date <= as_of. Returns per-fiscal-year Tonghuashun vs EastMoney mean/median "
        "EPS, ranges, institution counts, forward PE at the current quote, local "
        "latest-report/latest-annual baselines, warnings and a markdown report."
    ),
    annotations=READ_ONLY,
)
async def stock_compare_consensus_forecasts(
    secid: SECID,
    num_lookback_months: Annotated[
        JsonInteger | None,
        Field(
            ge=1,
            le=120,
            description=(
                "Override lookback window in months; omit to use Tonghuashun page window."
            ),
        ),
    ] = None,
) -> ForecastComparisonView:
    return await consensus.compare_consensus_forecasts(
        secid, num_lookback_months=num_lookback_months
    )


@tool(
    title="Verify market cap",
    description=(
        "Check reported market cap against price × total shares using float "
        "arithmetic. Returns deviation %, "
        "status (ok/warn/error) and the likely cause when the deviation is too large."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_verify_market_cap(
    price: Annotated[JsonNumber, Field(ge=0, description="Share price.")],
    shares: Annotated[JsonNumber, Field(ge=0, description="Total shares outstanding.")],
    reported_market_cap: Annotated[
        JsonNumber, Field(ge=0, description="Market cap stated in the report.")
    ],
    currency: Annotated[str, Field(description="Currency label, e.g. CNY.")] = "CNY",
) -> MarketCapVerificationView:
    return await valuation.verify_market_cap(price, shares, reported_market_cap, currency)


@tool(
    title="Verify valuation ratios",
    description=(
        "Compute PE, PB, ROE, P/FCF, FCF yield and dividend yield from raw per-share inputs."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_verify_valuation_ratios(
    price: Annotated[JsonNumber, Field(gt=0, description="Current share price.")],
    eps: Annotated[JsonNumber | None, Field(description="EPS (TTM or forecast); optional.")] = None,
    bvps: Annotated[JsonNumber | None, Field(description="Book value per share.")] = None,
    fcf_per_share: Annotated[
        JsonNumber | None, Field(description="Free cash flow per share.")
    ] = None,
    dividend_per_share: Annotated[
        JsonNumber | None, Field(description="Dividend per share.")
    ] = None,
) -> ValuationRatiosVerificationView:
    return await valuation.verify_valuation_ratios(
        price, eps, bvps, fcf_per_share, dividend_per_share
    )


@tool(
    title="Cross-validate a financial field",
    description=(
        "Compare one financial field across independent sources against their "
        "median. Flags deviations >1% (warn) and >5% (error); "
        "all_consistent uses tolerance (default 0.01, i.e. 1%)."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_cross_validate_field(
    field_name: Annotated[str, Field(description="Field label, e.g. 营业收入.")],
    sources: Annotated[
        list[CrossSource],
        Field(min_length=1, max_length=12, description="Source/value pairs."),
    ],
    unit: Annotated[str, Field(description="Unit label, e.g. 亿元.")] = "",
    tolerance: Annotated[
        JsonNumber, Field(ge=0, description="Maximum acceptable deviation as a decimal ratio.")
    ] = 1e-2,
) -> CrossValidationView:
    return await valuation.cross_validate_field(field_name, sources, unit, tolerance)


@tool(
    title="Three-scenario valuation",
    description=(
        "Project bull/base/bear target prices: EPS × (1+g)^years × exit PE. "
        "Pass three growth rates and three exit PEs in bullish, base, bearish "
        "order. All arithmetic uses floats."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def stock_compute_scenario_valuation(
    price: Annotated[JsonNumber, Field(gt=0, description="Current share price.")],
    eps: Annotated[JsonNumber, Field(description="Current or base EPS.")],
    growth_rates: Annotated[
        list[JsonNumber],
        Field(
            min_length=3,
            max_length=3,
            description="Annual growth rates: [乐观, 中性, 悲观], e.g. [0.15, 0.08, 0].",
        ),
    ],
    exit_pes: Annotated[
        list[JsonNumber],
        Field(
            min_length=3,
            max_length=3,
            description="Exit PEs: [乐观, 中性, 悲观], e.g. [25, 20, 15].",
        ),
    ],
    years: Annotated[JsonInteger, Field(ge=1, le=30, description="Forecast horizon in years.")] = 3,
    currency: Annotated[str, Field(description="Currency label.")] = "CNY",
) -> ScenarioValuationView:
    return await valuation.compute_scenario_valuation(
        price, eps, growth_rates, exit_pes, years, currency
    )


@tool(
    title="Arithmetic calculator",
    description=(
        "Evaluate a four-operation arithmetic expression with float arithmetic "
        "(numbers, parentheses, + - * / only). Use instead of mental math."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def eval_arithmetic_expr(
    expression: Annotated[str, Field(description="Arithmetic expression, e.g. (1.25*4)/3.")],
) -> ArithmeticEvaluationView:
    return await valuation.eval_arithmetic_expr(expression)


def run() -> None:
    """Serve astock_analysis over stdio."""
    serve_stdio(server)


if __name__ == "__main__":
    run()
