"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date
from pathlib import Path
from typing import Annotated

from pydantic import Field

from .common import LedgerTable, LedgerTransactionType


@dataclass(frozen=True, slots=True)
class LedgerTransactionInput:
    """One confirmed portfolio fact event to append to the ledger."""

    date: Date
    type: Annotated[
        LedgerTransactionType,
        Field(
            description=(
                "Event type: buy/sell/subscribe/redeem/dividend/deposit/withdraw/"
                "transfer/opening/fee/realized_pnl."
            )
        ),
    ]
    category: Annotated[
        str,
        Field(description="Asset class, e.g. 宽基/主题/个股/黄金/债券/现金."),
    ]
    name: Annotated[str, Field(description="Display name, e.g. 沪深300 or 应急金.")]
    instrument_id: Annotated[str | None, Field(description="SecID or instrument code.")] = None
    bucket: Annotated[str | None, Field(description="Cash bucket, e.g. 应急金/弹药库.")] = None
    quantity: Annotated[float | None, Field(description="Shares/grams; cash rows may omit.")] = None
    price: Annotated[float | None, Field(description="Trade price/NAV/unit cost.")] = None
    amount: Annotated[
        float | None,
        Field(description="Signed CNY cash delta: buy negative, sell/dividend positive."),
    ] = None
    total_cost: Annotated[
        float | None,
        Field(description="Exact total cost for opening rows or rounded cost basis."),
    ] = None
    realized_pnl: Annotated[
        float | None,
        Field(description="Realized P&L for sell/redeem or opening carry-forward."),
    ] = None
    fee: Annotated[float, Field(ge=0, description="Optional fee; default 0.")] = 0.0
    source: Annotated[str, Field(description="Source, e.g. app_confirm/doc_backfill.")] = "manual"
    note: Annotated[str, Field(description="Optional note.")] = ""
    supersedes_id: Annotated[
        str | None, Field(description="Previous txn_id corrected by this row.")
    ] = None


@dataclass(frozen=True, slots=True)
class LedgerSnapshotPositionInput:
    """One position/cash row passed to a ledger snapshot append."""

    category: Annotated[str, Field(description="Asset class, e.g. 宽基/个股/黄金/现金.")]
    name: Annotated[str, Field(description="Display name.")]
    bucket: Annotated[str | None, Field(description="Cash bucket when category is 现金.")] = None
    instrument_id: Annotated[str | None, Field(description="SecID or instrument code.")] = None
    quantity: Annotated[float | None, Field(description="Shares/grams; cash rows may omit.")] = None
    price: Annotated[float | None, Field(description="Valuation price/NAV/CNY per unit.")] = None
    market_value: Annotated[
        float | None,
        Field(description="Optional explicit market value; otherwise quantity × price."),
    ] = None
    cost: Annotated[float | None, Field(description="Exact total cost; default market value.")] = (
        None
    )
    price_date: Annotated[Date | None, Field(description="Date of the price/NAV.")] = None
    price_source: Annotated[str, Field(description="Price source.")] = "manual"


@dataclass(frozen=True)
class LedgerAppendSummary:
    ok: bool
    table: LedgerTable
    num_rows_added: int
    num_rows_skipped: int
    num_rows: int
    path: Path


@dataclass(frozen=True, slots=True)
class LedgerSnapshotPosition:
    snapshot_id: str
    as_of: Date
    category: str
    bucket: str | None
    instrument_id: str | None
    name: str
    quantity: float | None
    price: float | None
    market_value: float
    cost: float
    weight: float
    price_date: Date | None
    price_source: str
    document_hash: str | None


@dataclass(frozen=True, slots=True)
class LedgerSnapshotData:
    snapshot_id: str
    as_of: Date
    total_market_value: float
    total_cost: float
    pnl: float
    return_ratio: float | None
    realized_pnl: float
    positions: list[LedgerSnapshotPosition]


@dataclass(frozen=True, slots=True)
class LedgerSnapshotEmpty:
    realized_pnl: float


type LedgerSnapshotState = LedgerSnapshotData | LedgerSnapshotEmpty


@dataclass(frozen=True)
class LedgerSnapshot:
    ok: bool
    state: LedgerSnapshotState


@dataclass(frozen=True)
class LedgerBackup:
    ok: bool
    path: Path
    files: list[Path]


@dataclass(frozen=True, slots=True)
class LedgerReportSnapshot:
    as_of: Date
    snapshot_id: str
    total_market_value: float
    total_cost: float
    pnl: float
    return_ratio: float | None


@dataclass(frozen=True, slots=True)
class LedgerReportSummary:
    baseline_realized: float
    dividends: float
    realized_total: float
    unrealized: float


@dataclass(frozen=True, slots=True)
class LedgerWeightDriftEntry:
    name: str
    category: str
    first_weight: float
    last_weight: float
    delta: float


@dataclass(frozen=True)
class LedgerReport:
    ok: bool
    snapshots: list[LedgerReportSnapshot]
    summary: LedgerReportSummary
    xirr: float | None
    weight_drift: list[LedgerWeightDriftEntry]


@dataclass(frozen=True)
class LedgerBaseline:
    ok: bool
    snapshot_id: str
    as_of: Date
    num_transactions_added: int
    num_rows_snapshot: int
    total_market_value: float
    total_cost: float
    realized_pnl: float


@dataclass(frozen=True)
class LedgerVerification:
    ok: bool
    checks_passed: bool
    num_transactions: int
    num_snapshots: int
    num_reconciliations: int
    errors: list[str]
    warnings: list[str]
