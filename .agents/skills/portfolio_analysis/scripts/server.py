"""portfolio_analysis MCP server (stdio transport).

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

from golden_duckie.core.http import http_state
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
from golden_duckie.portfolio import calc, documents, ledger
from golden_duckie.portfolio.models import (
    Bucket,
    ClassFlow,
    ClassTarget,
    LedgerSnapshotPositionInput,
    LedgerTransactionInput,
    MarketObservation,
    MigrationItem,
    Position,
    ReconciliationStatus,
    TriggerRule,
)
from golden_duckie.portfolio.presenters.responses import (
    CashflowPlanView,
    DocumentAuditView,
    GlidePathView,
    LedgerAppendSummaryView,
    LedgerBackupView,
    LedgerBaselineView,
    LedgerReportView,
    LedgerSnapshotView,
    LedgerVerificationView,
    MADeviationView,
    MigrationPlanView,
    PortfolioValuationView,
    RebalancePlanView,
    ReconciliationReportView,
    TriggerCheckView,
)

log = logging.getLogger("portfolio_analysis")

SECID = Annotated[
    SecID,
    Field(description="A-share secid, e.g. 1.601899 (resolve via market_search_instrument)."),
]

INSTRUCTIONS = (
    "Portfolio arithmetic for a CNY portfolio: market value (quantity x price), "
    "cost, P&L, return, weights, totals by asset class, index moving-average "
    "deviation from the local astock_data Parquet store, static-price glide "
    "paths, rebalance drift and trades, monthly cash-flow splits, price-level "
    "trigger checks, scheduled migration tranches, a warn-only "
    "markdown consistency audit, and an append-only Parquet ledger for "
    "confirmed transactions and dated snapshots. This server never fetches "
    "prices: pass closes, NAVs and shares in. Money is CNY rounded to 2dp; "
    "weights are market-value weights including cash."
)


server = MCPServer(
    name="portfolio_analysis",
    title="Portfolio arithmetic",
    version="1.0.0",
    instructions=INSTRUCTIONS,
    lifespan=http_state_lifespan,
)


# ---- MCP adapter -----------------------------------------------------------


_adapter = McpToolAdapter(server, log)
tool = _adapter.tool


# ---- tools -----------------------------------------------------------------


@tool(
    title="Value holdings",
    description=(
        "Value positions and aggregate them by asset class, with P&L, return %, "
        "weight % and a markdown table. market value = quantity x price; cost = "
        "quantity x cost_per_unit unless total_cost is supplied."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def portfolio_calculate_value(
    positions: Annotated[
        list[Position],
        Field(
            min_length=1,
            description=(
                "Holdings. Stocks: quantity=shares, price=close. OTC funds: "
                "quantity=shares, price=unit NAV. Gold: quantity=grams, "
                "price=元/g."
            ),
        ),
    ],
    cash: Annotated[
        JsonNumber,
        Field(ge=0, description="Extra cash; its cost equals its market value."),
    ] = 0.0,
) -> PortfolioValuationView:
    return await asyncio.to_thread(calc.calculate_valuation, positions, cash)


@tool(
    title="Index deviation from its MA",
    description=(
        "Close versus moving-average deviation from the locally stored Parquet "
        "data (synced by astock_data.market_sync_kline). Returns date, close, MA and "
        "deviation % per bar with a markdown table."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def market_get_ma_deviation(
    secids: Annotated[
        list[SECID],
        Field(
            min_length=1,
            max_length=12,
            description=(
                "Explicit secids such as 1.000300 / 1.000001 / 0.399006 / "
                "2.930955; aliases are not accepted."
            ),
        ),
    ],
    window: Annotated[
        JsonInteger,
        Field(ge=2, le=2000, description="Moving-average length."),
    ] = 500,
    tail: Annotated[JsonInteger, Field(ge=1, le=60, description="Most recent bars to return.")] = 3,
    period: Annotated[
        Period, Field(description="Bar period stored by astock_data.")
    ] = Period.DAILY,
    adjust: Annotated[
        Adjust, Field(description="Price adjustment stored by astock_data.")
    ] = Adjust.FORWARD,
) -> MADeviationView:
    return await asyncio.to_thread(calc.compute_ma_deviation, secids, window, tail, period, adjust)


@tool(
    title="Glide path",
    description=(
        "Project asset-class weights at fixed month marks assuming static prices "
        "and fixed monthly contributions. Use it for dilution paths such as "
        "'the gold weight falls as new money buys broad funds'."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def portfolio_get_glide_path(
    current: Annotated[
        list[ClassFlow],
        Field(
            min_length=1,
            description="Current value and monthly contribution per asset class.",
        ),
    ],
    months: Annotated[
        list[JsonInteger] | None,
        Field(
            description="Month marks to project, e.g. [0, 6, 12, 24, 30].",
            max_length=24,
        ),
    ] = None,
) -> GlidePathView:
    return await asyncio.to_thread(calc.compute_glide_path, current, months)


@tool(
    title="Rebalance plan",
    description=(
        "Compare current class values with target weights and list the trades "
        "outside a drift band. targets must sum to 1. No trade is executed."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def portfolio_get_rebalance_plan(
    current: Annotated[
        list[ClassFlow],
        Field(min_length=1, description="Current value per asset class."),
    ],
    targets: Annotated[
        list[ClassTarget],
        Field(
            min_length=1,
            max_length=30,
            description=(
                "Target weight as a decimal ratio per class, e.g. "
                "[{name: 黄金, target_weight: 0.2}, {name: 基金, "
                "target_weight: 0.8}]; must sum to 1."
            ),
        ),
    ],
    band: Annotated[
        JsonNumber,
        Field(gt=0, le=1, description="Drift threshold as a decimal ratio."),
    ] = 5e-2,
) -> RebalancePlanView:
    return await asyncio.to_thread(calc.compute_rebalance_plan, current, targets, band)


@tool(
    title="Monthly cash-flow split",
    description=(
        "Split a monthly surplus across buckets. At most one bucket may be the "
        "balancing one that absorbs the remainder. Returns monthly and annual "
        "amounts, share of surplus, unallocated remainder and a markdown table."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def portfolio_get_cashflow_plan(
    income: Annotated[JsonNumber, Field(gt=0, description="Monthly income in CNY.")],
    expense: Annotated[JsonNumber, Field(ge=0, description="Monthly expense in CNY.")],
    buckets: Annotated[
        list[Bucket],
        Field(min_length=1, description="Budget lines; at most one balancing."),
    ],
) -> CashflowPlanView:
    return await asyncio.to_thread(calc.compute_cashflow_plan, income, expense, buckets)


@tool(
    title="Check price triggers",
    description=(
        "Evaluate price-level rules against supplied closing values and return "
        "the distance to each level, whether it fired, and the action. Pass "
        "closes, not intraday prices."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def portfolio_check_triggers(
    items: Annotated[
        list[TriggerRule],
        Field(min_length=1, description="Level rules to evaluate."),
    ],
) -> TriggerCheckView:
    return await asyncio.to_thread(calc.check_triggers, items)


@tool(
    title="Migration tranches",
    description=(
        "Split a scheduled exit into tranches. Returns the sell amount and "
        "remaining value per item per batch with a markdown table. Amounts are "
        "based on current values: recompute on the execution day."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def portfolio_get_migration_plan(
    items: Annotated[
        list[MigrationItem],
        Field(min_length=1, description="Positions to exit, with current values."),
    ],
    dates: Annotated[
        list[Date] | None,
        Field(
            description="Execution date per batch, ISO YYYY-MM-DD.",
            max_length=12,
        ),
    ] = None,
    weights: Annotated[
        list[JsonNumber] | None,
        Field(description="Batch weights; default equal thirds.", max_length=12),
    ] = None,
) -> MigrationPlanView:

    return await asyncio.to_thread(calc.compute_migration_plan, items, dates, weights)


@tool(
    title="Append ledger transactions",
    description=(
        "Append confirmed portfolio facts to research/portfolio/ledger/transactions.parquet. "
        "Append-only: duplicate txn_id or duplicate identical rows are rejected; "
        "use supersedes_id for corrections. Values are stored as Float64 with "
        "fixed-decimal rounding at write boundaries."
    ),
    annotations=WRITE_LOCAL,
)
async def ledger_append_transactions(
    transactions: Annotated[
        list[LedgerTransactionInput],
        Field(min_length=1, description="Confirmed transaction facts to append."),
    ],
) -> LedgerAppendSummaryView:
    return await asyncio.to_thread(ledger.append_transactions, transactions)


@tool(
    title="Append ledger snapshot",
    description=(
        "Append one dated valuation snapshot to snapshots.parquet. The tool "
        "computes market value (quantity × price), weights and totals with "
        "fixed-decimal rounding at boundaries; the snapshot_id must be new."
    ),
    annotations=WRITE_LOCAL,
)
async def ledger_append_snapshot(
    snapshot_id: Annotated[str, Field(description="Unique snapshot ID, e.g. 2026-12-16.")],
    as_of: Annotated[Date, Field(description="Valuation date (close/NAV as_of).")],
    positions: Annotated[
        list[LedgerSnapshotPositionInput],
        Field(min_length=1, description="Position and cash entries."),
    ],
    document_hash: Annotated[
        str, Field(description="Optional sha256 of my_portfolio.md at capture time.")
    ] = "",
) -> LedgerAppendSummaryView:
    return await asyncio.to_thread(
        ledger.append_snapshot, snapshot_id, as_of, positions, document_hash
    )


@tool(
    title="Read latest ledger snapshot",
    description=(
        "Read the latest ledger snapshot, or the snapshot for a specific as_of "
        "date, with market value, cost, P&L, return and weights."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def ledger_get_snapshot(
    as_of: Annotated[
        Date | None, Field(description="Optional valuation date; default latest.")
    ] = None,
) -> LedgerSnapshotView:
    return await asyncio.to_thread(ledger.get_snapshot, None, as_of)


@tool(
    title="Reconcile document with ledger",
    description=(
        "Compare my_portfolio.md allocation, gold and fund tables with the "
        "matching ledger snapshot (same data date). Reports date mismatch, "
        "missing snapshot and numeric differences; never rewrites files."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def ledger_check_document(
    document_path: Annotated[
        Path, Field(description="Markdown path, e.g. research/portfolio/my_portfolio.md.")
    ] = Path("research/portfolio/my_portfolio.md"),
    as_of: Annotated[
        Date | None, Field(description="Optional snapshot date; default document date.")
    ] = None,
) -> ReconciliationReportView:
    return await asyncio.to_thread(documents.reconcile_ledger_document_file, document_path, as_of)


@tool(
    title="Reconcile document with market observations",
    description=(
        "Compare the market/stock/fund tables in my_portfolio.md with external "
        "observations. Pass observations explicitly for an offline compare, or "
        "omit them to auto-fetch daily closes/NAVs from astock_data. Reports "
        "value/change/date mismatches and unverified rows; never rewrites files."
    ),
    annotations=READ_ONLY,
)
async def portfolio_check_market_observations(
    observations: Annotated[
        list[MarketObservation] | None,
        Field(
            description=("External observations to compare; omit to auto-fetch from astock_data.")
        ),
    ] = None,
    document_path: Annotated[
        Path, Field(description="Markdown path, e.g. research/portfolio/my_portfolio.md.")
    ] = Path("research/portfolio/my_portfolio.md"),
    as_of: Annotated[
        Date | None,
        Field(description="Observation date; defaults to the document data date."),
    ] = None,
) -> ReconciliationReportView:
    report, _unresolved = await documents.check_market_observations_for_document(
        document_path,
        observations,
        as_of,
        state=http_state(),
    )
    return report


@tool(
    title="Build ledger baseline from document",
    description=(
        "Parse my_portfolio.md tables and append the opening facts, realized "
        "P&L carry-forward and first snapshot for a go-live baseline (2027-01-01)."
    ),
    annotations=WRITE_LOCAL,
)
async def ledger_build_baseline(
    as_of: Annotated[Date, Field(description="Baseline valuation date.")],
    document_path: Annotated[
        Path, Field(description="Markdown path, e.g. research/portfolio/my_portfolio.md.")
    ] = Path("research/portfolio/my_portfolio.md"),
    snapshot_id: Annotated[str | None, Field(description="Optional snapshot_id override.")] = None,
) -> LedgerBaselineView:
    return await asyncio.to_thread(
        documents.build_baseline_from_document_file,
        document_path,
        as_of,
        snapshot_id,
    )


@tool(
    title="Ledger history report",
    description=(
        "Return snapshot history, realized/unrealized summary, XIRR and weight "
        "drift for the ledger, optionally within a date range."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def ledger_get_report(
    start: Annotated[Date | None, Field(description="Optional start date.")] = None,
    end: Annotated[Date | None, Field(description="Optional end date.")] = None,
) -> LedgerReportView:
    return await asyncio.to_thread(ledger.get_history_report, None, start, end)


@tool(
    title="Backup ledger",
    description="Copy ledger Parquet files and manifest into a timestamped backup folder.",
    annotations=WRITE_LOCAL,
)
async def ledger_backup_files(
    out_dir: Annotated[Path, Field(description="Destination backup directory.")],
) -> LedgerBackupView:
    return await asyncio.to_thread(ledger.backup_files, out_dir)


@tool(
    title="Record manual reconciliation",
    description=(
        "Append a monthly manual App/broker reconciliation status (ok/diff) to "
        "reconciliations.parquet for audit trail."
    ),
    annotations=WRITE_LOCAL,
)
async def ledger_record_manual_reconciliation(
    as_of: Annotated[Date, Field(description="Portfolio date reconciled.")],
    status: Annotated[ReconciliationStatus, Field(description="ok or diff.")],
    note: Annotated[str, Field(description="Checklist notes / diff details.")],
    source: Annotated[str, Field(description="Source label; default manual.")] = "manual",
) -> LedgerAppendSummaryView:
    return await asyncio.to_thread(ledger.record_manual_reconciliation, as_of, status, note, source)


@tool(
    title="Verify ledger",
    description=(
        "Verify ledger schemas, duplicate IDs, correction links, snapshot "
        "arithmetic, manifest hashes and event-replay consistency."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def ledger_verify_integrity() -> LedgerVerificationView:
    return await asyncio.to_thread(ledger.verify_integrity)


@tool(
    title="Audit portfolio document",
    description=(
        "Deterministically audit a local portfolio markdown file and return "
        "warnings only: metadata presence, table column counts, total-row sums, "
        "holdings/gold/fund arithmetic and trigger-distance consistency. "
        "Never rewrites the file; review warnings before editing text."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def portfolio_audit_document(
    path: Annotated[
        Path,
        Field(description="Local markdown path, e.g. research/portfolio/my_portfolio.md."),
    ],
) -> DocumentAuditView:
    return await asyncio.to_thread(documents.audit_document_file, path)


def run() -> None:
    """Serve portfolio_analysis over stdio."""
    serve_stdio(server)


if __name__ == "__main__":
    run()
