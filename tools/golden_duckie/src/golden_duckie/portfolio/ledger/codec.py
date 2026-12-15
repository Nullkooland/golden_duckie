"""Ledger codec."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime as DateTime
from typing import Any

import polars as pl

from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.rounding import (
    BOUNDARY_EPS,
    ZERO_EPS,
    round_money,
    round_unit,
)
from golden_duckie.portfolio.models import (
    LedgerSnapshotPositionInput,
    LedgerTransactionInput,
    LedgerTransactionType,
)

from .common import _HOLDING_TXN_TYPES


def _now() -> DateTime:
    return get_now_cn()


def _market_value_tolerance(computed: float) -> float:
    """Allow quantity×price rounding when NAV/price is stored at 4 decimals."""
    return max(5e-2, round_money(computed * 1e-4))


def _canonical_id(parts: dict[str, Any]) -> str:
    encoded = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return "txn-" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


@dataclass(frozen=True, slots=True)
class _TransactionMeta:
    event_date: Date
    txn_type: LedgerTransactionType
    category: str
    name: str
    fee: float
    source: str
    note: str
    supersedes_id: str | None


@dataclass(frozen=True, slots=True)
class _HoldingTransaction:
    meta: _TransactionMeta
    instrument_id: str
    quantity: float
    bucket: str | None
    price: float | None
    total_cost: float | None
    amount: float | None


@dataclass(frozen=True, slots=True)
class _DividendTransaction:
    meta: _TransactionMeta
    instrument_id: str
    quantity: float | None
    amount: float | None
    bucket: str | None


@dataclass(frozen=True, slots=True)
class _CashTransaction:
    meta: _TransactionMeta
    amount: float
    bucket: str | None


@dataclass(frozen=True, slots=True)
class _TransferTransaction:
    meta: _TransactionMeta
    amount: float
    bucket: str


@dataclass(frozen=True, slots=True)
class _FeeTransaction:
    meta: _TransactionMeta
    amount: float


@dataclass(frozen=True, slots=True)
class _RealizedPnlTransaction:
    meta: _TransactionMeta
    amount: float
    instrument_id: str | None


@dataclass(frozen=True, slots=True)
class _OpeningTransaction:
    meta: _TransactionMeta
    bucket: str | None
    instrument_id: str | None
    quantity: float | None
    price: float | None
    amount: float | None
    total_cost: float | None
    realized_pnl: float | None


type _ParsedTransaction = (
    _HoldingTransaction
    | _DividendTransaction
    | _CashTransaction
    | _TransferTransaction
    | _FeeTransaction
    | _RealizedPnlTransaction
    | _OpeningTransaction
)


def _parse_transaction(item: LedgerTransactionInput) -> _ParsedTransaction:
    raw_type = item.type.strip().lower()
    try:
        txn_type = LedgerTransactionType(raw_type)
    except ValueError:
        raise InvalidInputError(f"unsupported transaction type: {item.type!r}") from None
    category = item.category.strip()
    name = item.name.strip()
    if not category or not name:
        raise InvalidInputError("transaction category and name must not be empty")
    instrument_id = _strip_optional(item.instrument_id)
    bucket = _strip_optional(item.bucket)
    quantity = item.quantity
    price = item.price
    amount = item.amount
    total_cost = item.total_cost
    realized_pnl = item.realized_pnl
    fee = item.fee or 0.0
    if fee < 0:
        raise InvalidInputError("fee must be >= 0")
    if quantity is not None and quantity < 0:
        raise InvalidInputError("quantity must be >= 0")
    if price is not None and price < 0:
        raise InvalidInputError("price must be >= 0")
    if total_cost is not None and total_cost < 0:
        raise InvalidInputError("total_cost must be >= 0")
    meta = _TransactionMeta(
        event_date=item.date,
        txn_type=txn_type,
        category=category,
        name=name,
        fee=fee,
        source=item.source.strip() or "manual",
        note=item.note.strip(),
        supersedes_id=_strip_optional(item.supersedes_id),
    )
    if txn_type in _HOLDING_TXN_TYPES:
        if instrument_id is None:
            raise InvalidInputError(f"{txn_type} requires instrument_id")
        if quantity is None or quantity <= 0:
            raise InvalidInputError(f"{txn_type} requires quantity > 0")
        if price is None and total_cost is None and amount is None:
            raise InvalidInputError(f"{txn_type} requires price, total_cost or amount")
        return _HoldingTransaction(meta, instrument_id, quantity, bucket, price, total_cost, amount)
    if txn_type is LedgerTransactionType.DIVIDEND:
        if instrument_id is None:
            raise InvalidInputError("dividend requires instrument_id")
        if quantity is None and amount is None:
            raise InvalidInputError("dividend requires amount or quantity")
        return _DividendTransaction(meta, instrument_id, quantity, amount, bucket)
    if txn_type in {LedgerTransactionType.DEPOSIT, LedgerTransactionType.WITHDRAW}:
        if amount is None or amount == 0:
            raise InvalidInputError(f"{txn_type} requires non-zero amount")
        return _CashTransaction(meta, amount, bucket)
    if txn_type is LedgerTransactionType.TRANSFER:
        if amount is None or amount == 0:
            raise InvalidInputError("transfer requires non-zero amount")
        if bucket is None:
            raise InvalidInputError("transfer requires bucket")
        return _TransferTransaction(meta, amount, bucket)
    if txn_type is LedgerTransactionType.FEE:
        if amount is None or amount == 0:
            raise InvalidInputError("fee event requires non-zero amount")
        return _FeeTransaction(meta, amount)
    if txn_type is LedgerTransactionType.REALIZED_PNL:
        if amount is None:
            raise InvalidInputError("realized_pnl requires signed amount")
        return _RealizedPnlTransaction(meta, amount, instrument_id)
    if all(value is None for value in (quantity, amount, total_cost, realized_pnl)):
        raise InvalidInputError("opening requires quantity, amount, total_cost or realized_pnl")
    return _OpeningTransaction(
        meta, bucket, instrument_id, quantity, price, amount, total_cost, realized_pnl
    )


def _transaction_fields(
    parsed: _ParsedTransaction,
) -> tuple[
    str | None, str | None, float | None, float | None, float | None, float | None, float | None
]:
    if isinstance(parsed, _HoldingTransaction):
        return (
            parsed.bucket,
            parsed.instrument_id,
            parsed.quantity,
            parsed.price,
            parsed.amount,
            parsed.total_cost,
            None,
        )
    if isinstance(parsed, _DividendTransaction):
        return (
            parsed.bucket,
            parsed.instrument_id,
            parsed.quantity,
            None,
            parsed.amount,
            None,
            None,
        )
    if isinstance(parsed, _CashTransaction):
        return (parsed.bucket, None, None, None, parsed.amount, None, None)
    if isinstance(parsed, _TransferTransaction):
        return (parsed.bucket, None, None, None, parsed.amount, None, None)
    if isinstance(parsed, _FeeTransaction):
        return (None, None, None, None, parsed.amount, None, None)
    if isinstance(parsed, _RealizedPnlTransaction):
        return (None, parsed.instrument_id, None, None, parsed.amount, None, None)
    return (
        parsed.bucket,
        parsed.instrument_id,
        parsed.quantity,
        parsed.price,
        parsed.amount,
        parsed.total_cost,
        parsed.realized_pnl,
    )


def _normalize_transaction(item: LedgerTransactionInput, recorded_at: DateTime) -> dict[str, Any]:
    parsed = _parse_transaction(item)
    meta = parsed.meta
    bucket, instrument_id, quantity, price, amount, total_cost, realized_pnl = _transaction_fields(
        parsed
    )
    canonical = {
        "date": meta.event_date.isoformat(),
        "type": meta.txn_type.value,
        "category": meta.category,
        "bucket": bucket,
        "instrument_id": instrument_id,
        "name": meta.name,
        "quantity": f"{round_unit(quantity):.4f}" if quantity is not None else None,
        "price": f"{round_unit(price):.4f}" if price is not None else None,
        "amount": f"{round_money(amount):.2f}" if amount is not None else None,
        "total_cost": f"{round_money(total_cost):.2f}" if total_cost is not None else None,
        "realized_pnl": f"{round_money(realized_pnl):.2f}" if realized_pnl is not None else None,
        "fee": f"{round_money(meta.fee):.2f}",
        "source": meta.source,
        "note": meta.note,
        "supersedes_id": meta.supersedes_id,
    }
    return {
        "txn_id": _canonical_id(canonical),
        "date": meta.event_date,
        "type": meta.txn_type.value,
        "category": meta.category,
        "bucket": bucket,
        "instrument_id": instrument_id,
        "name": meta.name,
        "quantity": round_unit(quantity) if quantity is not None else None,
        "price": round_unit(price) if price is not None else None,
        "amount": round_money(amount) if amount is not None else None,
        "total_cost": round_money(total_cost) if total_cost is not None else None,
        "realized_pnl": round_money(realized_pnl) if realized_pnl is not None else None,
        "fee": round_money(meta.fee),
        "source": meta.source,
        "recorded_at": recorded_at,
        "note": meta.note,
        "supersedes_id": meta.supersedes_id,
    }


def _iso_scalar(value: object) -> str | None:
    if isinstance(value, DateTime):
        return value.isoformat()
    if isinstance(value, Date):
        return value.isoformat()
    return None


def _snapshot_key(record: Mapping[str, object]) -> tuple[str, str, str]:
    category = record["category"]
    instrument = record["instrument_id"]
    bucket = record["bucket"]
    return (
        category if isinstance(category, str) else "",
        instrument if isinstance(instrument, str) else "",
        bucket if isinstance(bucket, str) else "",
    )


def _normalize_snapshot_positions(
    positions: list[LedgerSnapshotPositionInput],
    snapshot_id: str,
    as_of: Date,
    document_hash: str,
    recorded_at: DateTime,
) -> list[dict[str, Any]]:
    if not snapshot_id.strip():
        raise InvalidInputError("snapshot_id must not be empty")
    if not positions:
        raise InvalidInputError("snapshot requires at least one position")
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in positions:
        category = item.category.strip()
        name = item.name.strip()
        if not category or not name:
            raise InvalidInputError("snapshot row category and name must not be empty")
        bucket = _strip_optional(item.bucket)
        instrument_id = _strip_optional(item.instrument_id)
        quantity = item.quantity
        price = item.price
        market_value = item.market_value
        cost = item.cost
        if quantity is not None and quantity < 0:
            raise InvalidInputError(f"{name}: quantity must be >= 0")
        if price is not None and price < 0:
            raise InvalidInputError(f"{name}: price must be >= 0")
        if quantity is not None and price is not None:
            computed = round_money(quantity * price)
            if market_value is None:
                market_value = computed
            elif abs(round_money(market_value) - computed) > (
                _market_value_tolerance(computed) + BOUNDARY_EPS
            ):
                raise InvalidInputError(
                    f"{name}: market_value {market_value} != quantity × price {computed}"
                )
        if market_value is None or market_value < 0:
            raise InvalidInputError(f"{name}: market_value is required and must be >= 0")
        market_value = round_money(market_value)
        if cost is None:
            cost = market_value
        if cost < 0:
            raise InvalidInputError(f"{name}: cost must be >= 0")
        cost = round_money(cost)
        price_date = item.price_date or (as_of if price is not None else None)
        record = {
            "snapshot_id": snapshot_id.strip(),
            "as_of": as_of,
            "category": category,
            "bucket": bucket,
            "instrument_id": instrument_id,
            "name": name,
            "quantity": round_unit(quantity) if quantity is not None else None,
            "price": round_unit(price) if price is not None else None,
            "market_value": market_value,
            "cost": cost,
            "price_date": price_date,
            "price_source": item.price_source.strip() or "manual",
            "document_hash": document_hash.strip() or None,
            "recorded_at": recorded_at,
        }
        key = _snapshot_key(record)
        if key in seen:
            raise InvalidInputError(f"duplicate snapshot row: {key}")
        seen.add(key)
        normalized.append(record)

    normalized_frame = pl.DataFrame(normalized).with_columns(
        pl.lit(None, dtype=pl.Float64).alias("weight")
    )
    total = normalized_frame.lazy().select(pl.col("market_value").sum()).collect().item()
    if total is None or float(total) <= ZERO_EPS:
        raise InvalidInputError("snapshot total market value must be > 0")
    weighted = (
        normalized_frame.lazy()
        .with_columns((pl.col("market_value") / pl.lit(float(total))).round(6).alias("weight"))
        .collect()
    )
    weight_sum = weighted.lazy().select(pl.col("weight").sum()).collect().item() or 0.0
    if abs(float(weight_sum) - 1.0) > 5e-4 + BOUNDARY_EPS:
        raise InvalidInputError(f"snapshot weights sum to {weight_sum:.6f}, expected 1")
    return weighted.to_dicts()


def _canonical_reconciliation_id(as_of: Date, source: str, status: str, note: str) -> str:
    encoded = json.dumps(
        {
            "as_of": as_of.isoformat(),
            "source": source,
            "status": status,
            "note": note,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return "record-" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def _decode_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _row_key_expr() -> pl.Expr:
    has_instrument = pl.col("instrument_id").is_not_null() & (pl.col("instrument_id") != "")
    return (
        pl.when(has_instrument)
        .then(pl.col("category") + pl.lit(":") + pl.col("instrument_id"))
        .otherwise(
            pl.col("category") + pl.lit(":bucket:") + pl.coalesce(pl.col("bucket"), pl.col("name"))
        )
    )


def _row_key(category: str, instrument_id: str | None, bucket: str | None, name: str) -> str:
    if instrument_id is not None:
        return f"{category}:{instrument_id}"
    return f"{category}:bucket:{bucket or name}"
