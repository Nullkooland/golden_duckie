"""Ledger snapshot and history reports."""

from datetime import date as Date
from pathlib import Path

import polars as pl

from golden_duckie.core.rounding import round_money, round_to
from golden_duckie.core.views import build_view
from golden_duckie.portfolio.models import (
    LedgerReport,
    LedgerReportSnapshot,
    LedgerReportSummary,
    LedgerSnapshot,
    LedgerSnapshotData,
    LedgerSnapshotEmpty,
    LedgerSnapshotPosition,
    LedgerWeightDriftEntry,
)
from golden_duckie.portfolio.presenters import ledger as presenter
from golden_duckie.portfolio.presenters.responses import LedgerReportView, LedgerSnapshotView

from .codec import _decode_float, _row_key_expr
from .common import _SNAPSHOT_SCHEMA
from .store import (
    _get_root,
    _read_snapshots,
    _read_table,
    _read_transactions,
    _snapshots_path,
)


def _realized_total_safe(ledger_dir: Path | None) -> float:
    try:
        return _compute_realized_pnl_total(_read_transactions(ledger_dir))
    except ValueError, OSError:
        return 0.0


def _superseded_ids(transactions: pl.DataFrame) -> list[str]:
    if not transactions.height:
        return []
    return [str(value) for value in transactions["supersedes_id"].drop_nulls().unique().to_list()]


def _compute_realized_pnl_total(transactions: pl.DataFrame) -> float:
    """Sum active ``realized_pnl`` baseline events (signed)."""
    if not transactions.height:
        return 0.0
    superseded_ids = _superseded_ids(transactions)
    active = transactions.lazy()
    if superseded_ids:
        active = active.filter(~pl.col("txn_id").is_in(superseded_ids))
    total = (
        active.filter(pl.col("type") == "realized_pnl")
        .select(pl.col("amount").drop_nulls().sum())
        .collect()
        .item()
    )
    return round_money(float(total)) if total is not None else 0.0


def _dividend_total(transactions: pl.DataFrame, after: Date | None) -> float:
    if not transactions.height:
        return 0.0
    superseded_ids = _superseded_ids(transactions)
    dividends = transactions.lazy()
    if superseded_ids:
        dividends = dividends.filter(~pl.col("txn_id").is_in(superseded_ids))
    dividends = dividends.filter(pl.col("type") == "dividend")
    if after is not None:
        dividends = dividends.filter(pl.col("date") > after)
    total = dividends.select(pl.col("amount").drop_nulls().sum()).collect().item()
    return round_money(float(total)) if total is not None else 0.0


def _realized_baseline_date(transactions: pl.DataFrame) -> Date | None:
    if not transactions.height:
        return None
    superseded_ids = _superseded_ids(transactions)
    active = transactions.lazy()
    if superseded_ids:
        active = active.filter(~pl.col("txn_id").is_in(superseded_ids))
    value = (
        active.filter(pl.col("type") == "realized_pnl")
        .select(pl.col("date").max())
        .collect()
        .item()
    )
    return value if isinstance(value, Date) else None


def _snapshot_totals(frame: pl.DataFrame) -> tuple[float, float, float, float | None]:
    row = (
        frame.lazy()
        .select(
            pl.col("market_value").sum().alias("mv"),
            pl.col("cost").sum().alias("cost"),
        )
        .collect()
        .row(0, named=True)
    )
    total_mv = round_money(float(row["mv"] or 0.0))
    total_cost = round_money(float(row["cost"] or 0.0))
    pnl = round_money(total_mv - total_cost)
    return_ratio = (pnl / total_cost) if total_cost else None
    return total_mv, total_cost, pnl, return_ratio


def get_snapshot(
    ledger_dir: Path | None = None,
    as_of: Date | None = None,
) -> LedgerSnapshotView:
    """Return the latest snapshot (or the snapshot for ``as_of``) as a report."""
    frame = _read_snapshots(ledger_dir, as_of)
    if not frame.height:
        empty = LedgerSnapshot(
            ok=True,
            state=LedgerSnapshotEmpty(realized_pnl=_realized_total_safe(ledger_dir)),
        )
        return build_view(
            LedgerSnapshotView,
            empty,
            markdown=presenter.render_ledger_snapshot(empty),
        )
    snapshot_id = str(frame["snapshot_id"][0])
    snapshot_as_of = frame["as_of"][0]
    total_mv, total_cost, pnl, return_ratio = _snapshot_totals(frame)
    rows_out: list[LedgerSnapshotPosition] = []
    for row in frame.iter_rows(named=True):
        rows_out.append(
            LedgerSnapshotPosition(
                snapshot_id=row["snapshot_id"],
                as_of=row["as_of"],
                category=row["category"],
                bucket=row["bucket"],
                instrument_id=row["instrument_id"],
                name=row["name"],
                quantity=_decode_float(row["quantity"]),
                price=_decode_float(row["price"]),
                market_value=float(row["market_value"]),
                cost=float(row["cost"]),
                weight=float(row["weight"]),
                price_date=row["price_date"],
                price_source=row["price_source"],
                document_hash=row["document_hash"],
            )
        )
    result = LedgerSnapshot(
        ok=True,
        state=LedgerSnapshotData(
            snapshot_id=snapshot_id,
            as_of=snapshot_as_of,
            total_market_value=total_mv,
            total_cost=total_cost,
            pnl=pnl,
            return_ratio=round_to(return_ratio, 6) if return_ratio is not None else None,
            realized_pnl=_compute_realized_pnl_total(_read_transactions(ledger_dir)),
            positions=rows_out,
        ),
    )
    return build_view(
        LedgerSnapshotView,
        result,
        markdown=presenter.render_ledger_snapshot(result),
    )


def _active_transactions(transactions: pl.DataFrame) -> pl.DataFrame:
    if not transactions.height:
        return transactions
    superseded_ids = _superseded_ids(transactions)
    if not superseded_ids:
        return transactions
    return transactions.lazy().filter(~pl.col("txn_id").is_in(superseded_ids)).collect()


def _snapshot_series(
    ledger_dir: Path | None,
    start: Date | None,
    end: Date | None,
) -> list[tuple[str, Date, pl.DataFrame]]:
    frame = _read_table(_snapshots_path(_get_root(ledger_dir)), _SNAPSHOT_SCHEMA)
    if not frame.height:
        return []
    lazy = frame.lazy()
    if start is not None:
        lazy = lazy.filter(pl.col("as_of") >= start)
    if end is not None:
        lazy = lazy.filter(pl.col("as_of") <= end)
    selected = lazy.collect()
    if not selected.height:
        return []
    latest = (
        selected.lazy()
        .sort(["as_of", "recorded_at", "snapshot_id"])
        .group_by("as_of", maintain_order=True)
        .agg(pl.col("snapshot_id").last().alias("_latest_id"))
        .collect()
    )
    latest_by_day = dict(
        zip(latest["as_of"].to_list(), latest["_latest_id"].to_list(), strict=True)
    )
    series: list[tuple[str, Date, pl.DataFrame]] = []
    for day_frame in selected.sort("as_of").partition_by("as_of", maintain_order=True):
        as_of_value = day_frame["as_of"][0]
        latest_id = latest_by_day.get(as_of_value)
        if not isinstance(as_of_value, Date) or latest_id is None:
            continue
        chosen = day_frame.lazy().filter(pl.col("snapshot_id") == latest_id).collect()
        series.append((str(latest_id), as_of_value, chosen))
    return series


def _xirr(flows: list[tuple[Date, float]]) -> float | None:
    """Annualized money-weighted return (simple XIRR over date-diff years)."""
    if len(flows) < 2:
        return None
    if not any(amount < 0 for _, amount in flows) or not any(amount > 0 for _, amount in flows):
        return None
    dates = [flow_date for flow_date, _ in flows]
    if len(set(dates)) < 2:
        return None
    start = min(dates)
    flows_frame = (
        pl.DataFrame(
            {
                "date": [flow_date for flow_date, _ in flows],
                "amount": [amount for _, amount in flows],
            }
        )
        .lazy()
        .select(
            pl.col("date").cast(pl.Date),
            pl.col("amount").cast(pl.Float64),
            ((pl.col("date").cast(pl.Date) - pl.lit(start)).dt.total_days() / 365.0).alias("years"),
        )
        .collect()
    )

    def net_present_value(rate: float) -> float:
        value = (
            flows_frame.lazy()
            .select((pl.col("amount") / pl.lit(1.0 + rate).pow(pl.col("years"))).sum().alias("npv"))
            .collect()
            .item()
        )
        return float(value) if value is not None else 0.0

    low, high = -0.9999, 10.0
    low_value = net_present_value(low)
    if low_value * net_present_value(high) > 0:
        return None
    for _ in range(200):
        mid = (low + high) / 2
        mid_value = net_present_value(mid)
        if abs(mid_value) < 1e-9:
            break
        if low_value * mid_value < 0:
            high = mid
        else:
            low = mid
            low_value = mid_value
    return (low + high) / 2


def get_history_report(
    ledger_dir: Path | None = None,
    start: Date | None = None,
    end: Date | None = None,
) -> LedgerReportView:
    """History series, realized/unrealized split, XIRR and weight drift."""
    series = _snapshot_series(ledger_dir, start, end)
    all_transactions = _read_transactions(ledger_dir)
    active_transactions = _active_transactions(all_transactions)
    baseline_date = _realized_baseline_date(all_transactions)
    baseline = _compute_realized_pnl_total(all_transactions)
    dividends = _dividend_total(all_transactions, baseline_date)

    snapshots: list[LedgerReportSnapshot] = []
    for snapshot_id, snapshot_as_of, frame in series:
        total_mv, total_cost, pnl, return_ratio = _snapshot_totals(frame)
        snapshots.append(
            LedgerReportSnapshot(
                as_of=snapshot_as_of,
                snapshot_id=snapshot_id,
                total_market_value=total_mv,
                total_cost=total_cost,
                pnl=pnl,
                return_ratio=round_to(return_ratio, 6) if return_ratio is not None else None,
            )
        )

    unrealized = snapshots[-1].pnl if snapshots else 0.0
    summary = LedgerReportSummary(
        baseline_realized=baseline,
        dividends=dividends,
        realized_total=round_money(baseline + dividends),
        unrealized=unrealized,
    )

    flows: list[tuple[Date, float]] = []
    if series:
        first_date = series[0][1]
        first_total = _snapshot_totals(series[0][2])[0]
        flows.append((first_date, -first_total))
        flow_lf = active_transactions.lazy().filter(
            pl.col("type").is_in(["deposit", "withdraw"])
            & pl.col("amount").is_not_null()
            & (pl.col("date") > first_date)
        )
        if start is not None:
            flow_lf = flow_lf.filter(pl.col("date") >= start)
        if end is not None:
            flow_lf = flow_lf.filter(pl.col("date") <= end)
        flow_rows = (
            flow_lf.select(pl.col("date"), (-pl.col("amount")).alias("flow")).sort("date").collect()
        )
        for row in flow_rows.iter_rows(named=True):
            flow_date = row["date"]
            if isinstance(flow_date, Date):
                flows.append((flow_date, float(row["flow"])))
        last_date = series[-1][1]
        last_total = _snapshot_totals(series[-1][2])[0]
        flows.append((last_date, last_total))
    xirr = _xirr(flows)

    drift: list[LedgerWeightDriftEntry] = []
    if len(series) >= 2:
        first_weights = (
            series[0][2]
            .lazy()
            .select(
                _row_key_expr().alias("_key"),
                pl.col("weight").cast(pl.Float64).fill_null(0.0).alias("first_weight"),
                pl.col("name").alias("first_name"),
                pl.col("category").alias("first_category"),
            )
        )
        last_weights = (
            series[-1][2]
            .lazy()
            .select(
                _row_key_expr().alias("_key"),
                pl.col("weight").cast(pl.Float64).fill_null(0.0).alias("last_weight"),
                pl.col("name").alias("last_name"),
                pl.col("category").alias("last_category"),
            )
        )
        drift_frame = (
            first_weights.join(last_weights, on="_key", how="full", coalesce=True)
            .with_columns(
                pl.col("first_weight").fill_null(0.0),
                pl.col("last_weight").fill_null(0.0),
                pl.coalesce(pl.col("last_name"), pl.col("first_name")).alias("name"),
                pl.coalesce(pl.col("last_category"), pl.col("first_category")).alias("category"),
            )
            .with_columns((pl.col("last_weight") - pl.col("first_weight")).round(6).alias("delta"))
            .with_columns(pl.col("delta").abs().alias("_abs_delta"))
            .sort("_abs_delta", descending=True)
            .collect()
        )
        drift = [
            LedgerWeightDriftEntry(
                name=str(row["name"]),
                category=str(row["category"]),
                first_weight=float(row["first_weight"]),
                last_weight=float(row["last_weight"]),
                delta=float(row["delta"]),
            )
            for row in drift_frame.iter_rows(named=True)
        ]

    result = LedgerReport(
        ok=True,
        snapshots=snapshots,
        summary=summary,
        xirr=round_to(xirr, 6) if xirr is not None else None,
        weight_drift=drift,
    )
    return build_view(
        LedgerReportView,
        result,
        markdown=presenter.render_ledger_report(result),
    )
