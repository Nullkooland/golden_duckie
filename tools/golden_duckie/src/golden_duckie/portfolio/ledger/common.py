"""Shared ledger constants."""

import polars as pl
from polars._typing import SchemaDict

from golden_duckie.portfolio.models import (
    LedgerTransactionType,
    ReconciliationStatus,
)

_SCHEMA_VERSION = 5
_ALLOWED_TXN_TYPES: frozenset[str] = frozenset(kind.value for kind in LedgerTransactionType)
_HOLDING_TXN_TYPES = frozenset(
    [
        LedgerTransactionType.BUY,
        LedgerTransactionType.SELL,
        LedgerTransactionType.SUBSCRIBE,
        LedgerTransactionType.REDEEM,
    ]
)
_ALLOWED_RECONCILIATION_STATUSES: frozenset[str] = frozenset(
    status.value for status in ReconciliationStatus
)
_TRANSACTION_TYPE_ENUM: pl.Enum = pl.Enum([kind.value for kind in LedgerTransactionType])
_RECONCILIATION_STATUS_ENUM: pl.Enum = pl.Enum([status.value for status in ReconciliationStatus])
_TRANSACTION_SCHEMA: SchemaDict = {
    "txn_id": pl.String,
    "date": pl.Date,
    "type": _TRANSACTION_TYPE_ENUM,
    "category": pl.Categorical,
    "bucket": pl.Categorical,
    "instrument_id": pl.String,
    "name": pl.String,
    "quantity": pl.Float64,
    "price": pl.Float64,
    "amount": pl.Float64,
    "total_cost": pl.Float64,
    "realized_pnl": pl.Float64,
    "fee": pl.Float64,
    "source": pl.Categorical,
    "recorded_at": pl.Datetime("ms"),
    "note": pl.String,
    "supersedes_id": pl.String,
}
_SNAPSHOT_SCHEMA: SchemaDict = {
    "snapshot_id": pl.String,
    "as_of": pl.Date,
    "category": pl.Categorical,
    "bucket": pl.Categorical,
    "instrument_id": pl.String,
    "name": pl.String,
    "quantity": pl.Float64,
    "price": pl.Float64,
    "market_value": pl.Float64,
    "cost": pl.Float64,
    "weight": pl.Float64,
    "price_date": pl.Date,
    "price_source": pl.Categorical,
    "document_hash": pl.String,
    "recorded_at": pl.Datetime("ms"),
}
_RECONCILIATION_SCHEMA: SchemaDict = {
    "reconciliation_id": pl.String,
    "as_of": pl.Date,
    "source": pl.Categorical,
    "status": _RECONCILIATION_STATUS_ENUM,
    "note": pl.String,
    "recorded_at": pl.Datetime("ms"),
}
