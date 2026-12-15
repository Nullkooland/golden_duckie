"""Generated model submodule."""

from enum import StrEnum


class AssetKind(StrEnum):
    """Asset class of a holding."""

    STOCK = "stock"
    FUND = "fund"
    GOLD = "gold"
    BOND = "bond"
    CASH = "cash"
    OTHER = "other"


class TriggerOperator(StrEnum):
    """Comparison between a trigger value and its level."""

    BELOW = "below"
    ABOVE = "above"
    AT_OR_BELOW = "at_or_below"
    AT_OR_ABOVE = "at_or_above"


class TradeAction(StrEnum):
    """Rebalance action for a class."""

    HOLD = "hold"
    BUY = "buy"
    SELL = "sell"


class FindingSeverity(StrEnum):
    """Severity of a reconciliation finding."""

    INFO = "info"
    WARN = "warn"
    ERROR = "error"


class ObservationKind(StrEnum):
    """Document table kind used when reconciling market observations."""

    MARKET = "market"
    STOCK = "stock"
    FUND = "fund"


class LedgerTransactionType(StrEnum):
    """Supported fact types in the append-only transaction ledger."""

    BUY = "buy"
    SELL = "sell"
    SUBSCRIBE = "subscribe"
    REDEEM = "redeem"
    DIVIDEND = "dividend"
    DEPOSIT = "deposit"
    WITHDRAW = "withdraw"
    TRANSFER = "transfer"
    OPENING = "opening"
    FEE = "fee"
    REALIZED_PNL = "realized_pnl"


class ReconciliationStatus(StrEnum):
    """Outcome of one manual App/broker reconciliation."""

    OK = "ok"
    DIFF = "diff"


class LedgerTable(StrEnum):
    """Physical table written by an append operation."""

    TRANSACTIONS = "transactions"
    SNAPSHOTS = "snapshots"
    RECONCILIATIONS = "reconciliations"
