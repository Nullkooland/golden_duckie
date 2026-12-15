"""Offline report and chart CLI.

MCP servers are not part of this package; they live in
``.agents/skills/*/scripts/server.py``. These subcommands are the batch
counterparts of the analysis tools::

    golden-duckie analysis-indicators 1.601899 --period daily
    golden-duckie analysis-window-stats 1.601899 --bars 60
    golden-duckie analysis-level-distance 1.601899 --levels 18.5,20,22.4
    golden-duckie analysis-compare-performance 1.000300 1.601899 --bars 120
    golden-duckie analysis-render-chart 1.601899 --out data/charts/1.601899.html
"""

import argparse
import asyncio
import json
import sys
from datetime import date as Date
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from golden_duckie.astock_analysis.models import ChartOutput
from golden_duckie.astock_analysis.presenters.responses import (
    IndicatorAnalysisView,
    LevelDistanceView,
    PerformanceComparisonView,
    WindowStatsView,
)
from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.core.errors import DatasetNotFoundError, GoldenDuckieError, InvalidInputError
from golden_duckie.core.serialize import serialize_payload
from golden_duckie.core.types import Adjust, Period, SecID
from golden_duckie.portfolio import documents as portfolio_documents
from golden_duckie.portfolio import ledger
from golden_duckie.portfolio.models import (
    LedgerSnapshotPositionInput,
    LedgerTransactionInput,
    MarketObservation,
    ReconciliationStatus,
)
from golden_duckie.portfolio.presenters.responses import (
    DocumentAuditView,
    LedgerAppendSummaryView,
    LedgerBackupView,
    LedgerBaselineView,
    LedgerReportView,
    LedgerVerificationView,
    ReconciliationReportView,
)
from golden_duckie.workflows import technical as technical_workflow
from golden_duckie.workflows.visualize import render_chart

CliJsonPayload = (
    IndicatorAnalysisView
    | WindowStatsView
    | LevelDistanceView
    | PerformanceComparisonView
    | ChartOutput
    | DocumentAuditView
    | LedgerAppendSummaryView
    | LedgerBackupView
    | LedgerBaselineView
    | LedgerReportView
    | LedgerVerificationView
    | ReconciliationReportView
)

_TRANSACTIONS_ADAPTER: TypeAdapter[list[LedgerTransactionInput]] = TypeAdapter(
    list[LedgerTransactionInput]
)
_SNAPSHOT_POSITIONS_ADAPTER: TypeAdapter[list[LedgerSnapshotPositionInput]] = TypeAdapter(
    list[LedgerSnapshotPositionInput]
)
_OBSERVATIONS_ADAPTER: TypeAdapter[list[MarketObservation]] = TypeAdapter(list[MarketObservation])


def _read_json_file(path: Path, label: str) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise DatasetNotFoundError(f"{label} not found: {path}") from exc
    except OSError as exc:
        raise DatasetNotFoundError(f"{label} unreadable: {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise InvalidInputError(f"{label} is not valid JSON: {exc}") from exc


def _validate_payload[T](adapter: TypeAdapter[T], payload: object, label: str) -> T:
    try:
        return adapter.validate_python(payload)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'payload'}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False)
        )
        raise InvalidInputError(f"invalid {label}: {details}") from exc


def _secid(value: str) -> SecID:
    try:
        return parse_secid(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _iso_date(value: str) -> Date:
    try:
        return Date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected an ISO YYYY-MM-DD date, got {value!r}") from exc


def _add_series_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--period", type=Period, default=Period.DAILY)
    parser.add_argument("--adjust", type=Adjust, default=Adjust.FORWARD)


def _add_window_args(parser: argparse.ArgumentParser) -> None:
    _add_series_args(parser)
    parser.add_argument("--start", type=_iso_date, help="first trading day, YYYY-MM-DD")
    parser.add_argument("--end", type=_iso_date, help="last trading day, YYYY-MM-DD")
    parser.add_argument("--bars", type=int, help="use the last N bars instead of dates")


def _build_parser() -> argparse.ArgumentParser:
    """One argparse tree for every offline command."""
    parser = argparse.ArgumentParser(
        prog="golden-duckie",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    analyze = sub.add_parser(
        "analysis-indicators", help="indicator snapshot, signals, markdown report"
    )
    analyze.add_argument("code", type=_secid, help="Explicit secid, e.g. 1.601899")
    _add_series_args(analyze)
    analyze.add_argument("--tail", type=int, default=0, help="analyse only the last N bars")
    analyze.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    analyze.add_argument("--out", type=Path, help="also write the markdown report to this path")

    window = sub.add_parser("analysis-window-stats", help="window return, extremes, drawdown")
    window.add_argument("code", type=_secid)
    _add_window_args(window)
    window.add_argument("--json", action="store_true", help="print JSON")

    level = sub.add_parser("analysis-level-distance", help="distance from a price to given levels")
    level.add_argument("code", type=_secid)
    level.add_argument("--levels", required=True, help="comma-separated prices")
    level.add_argument("--price", type=float, help="reference price; default latest close")
    _add_series_args(level)
    level.add_argument("--json", action="store_true", help="print JSON")

    compare = sub.add_parser(
        "analysis-compare-performance", help="relative performance of 2-8 instruments"
    )
    compare.add_argument("codes", nargs="+", type=_secid)
    _add_window_args(compare)
    compare.add_argument("--json", action="store_true", help="print JSON")

    chart = sub.add_parser("analysis-render-chart", help="render the candlestick/volume/MACD page")
    chart.add_argument("code", type=_secid)
    _add_series_args(chart)
    chart.add_argument("--tail", type=int, default=250, help="bars to draw")
    chart.add_argument("--no-volume", action="store_true")
    chart.add_argument("--no-macd", action="store_true")
    chart.add_argument("--light", action="store_true", help="use the light theme")
    chart.add_argument("--width", type=int, default=1280)
    chart.add_argument("--height", type=int, default=780)
    chart.add_argument("--out", type=Path, help="output HTML path")

    audit_doc = sub.add_parser(
        "portfolio-audit-document",
        help="warn-only consistency audit for a portfolio markdown document",
    )
    audit_doc.add_argument(
        "path", type=Path, help="markdown path, e.g. research/portfolio/my_portfolio.md"
    )
    audit_doc.add_argument("--json", action="store_true", help="print JSON")

    ledger_verify = sub.add_parser(
        "ledger-verify-integrity",
        help="verify the append-only Parquet ledger schema, manifest and replay",
    )
    _ = ledger_verify

    ledger_history = sub.add_parser(
        "ledger-get-snapshot",
        help="show the latest ledger snapshot (or the snapshot for --as-of)",
    )
    ledger_history.add_argument("--as-of", type=_iso_date)
    ledger_history.add_argument("--json", action="store_true")

    ledger_append = sub.add_parser(
        "ledger-append-transactions",
        help="append transactions from a JSON array file",
    )
    ledger_append.add_argument("--file", type=Path, required=True)

    ledger_snapshot = sub.add_parser(
        "ledger-append-snapshot",
        help="append a valuation snapshot from a JSON object file",
    )
    ledger_snapshot.add_argument("--file", type=Path, required=True)

    reconcile_ledger = sub.add_parser(
        "ledger-check-document",
        help="reconcile my_portfolio.md with the matching ledger snapshot",
    )
    reconcile_ledger.add_argument(
        "--doc", type=Path, default=Path("research/portfolio/my_portfolio.md")
    )
    reconcile_ledger.add_argument("--as-of", type=_iso_date)
    reconcile_ledger.add_argument("--json", action="store_true", help="print JSON")

    reconcile_market = sub.add_parser(
        "portfolio-check-market-observations",
        help="reconcile my_portfolio.md market tables with external observations",
    )
    reconcile_market.add_argument(
        "--doc", type=Path, default=Path("research/portfolio/my_portfolio.md")
    )
    reconcile_market.add_argument("--as-of", type=_iso_date)
    reconcile_market.add_argument(
        "--file",
        type=Path,
        help="optional JSON list of MarketObservation objects; otherwise fetch close data",
    )
    reconcile_market.add_argument("--json", action="store_true", help="print JSON")

    get_history_report = sub.add_parser(
        "ledger-get-report",
        help="history report: snapshots, realized/unrealized split, XIRR and weight drift",
    )
    get_history_report.add_argument("--from", dest="from_date", type=_iso_date)
    get_history_report.add_argument("--to", dest="to_date", type=_iso_date)
    get_history_report.add_argument("--json", action="store_true", help="print JSON")

    ledger_backup = sub.add_parser(
        "ledger-backup-files",
        help="copy ledger Parquet + manifest into a timestamped backup folder",
    )
    ledger_backup.add_argument("--out", type=Path, required=True)

    ledger_baseline = sub.add_parser(
        "ledger-build-baseline",
        help="build opening baseline facts + first snapshot from my_portfolio.md",
    )
    ledger_baseline.add_argument(
        "--doc", type=Path, default=Path("research/portfolio/my_portfolio.md")
    )
    ledger_baseline.add_argument("--as-of", type=_iso_date, required=True)
    ledger_baseline.add_argument("--snapshot-id")

    ledger_reconcile_manual = sub.add_parser(
        "ledger-record-manual-reconciliation",
        help="record a manual App/broker reconciliation status",
    )
    ledger_reconcile_manual.add_argument("--as-of", type=_iso_date, required=True)
    ledger_reconcile_manual.add_argument("--status", choices=["ok", "diff"], required=True)
    ledger_reconcile_manual.add_argument("--note", required=True)
    ledger_reconcile_manual.add_argument("--source", default="manual")

    return parser


def _emit_json(result: CliJsonPayload) -> None:
    payload = json.loads(serialize_payload(result))
    payload.pop("markdown", None)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _run(args: argparse.Namespace) -> int:
    match args.command:
        case "analysis-indicators":
            result = asyncio.run(
                technical_workflow.analyze_indicators(
                    args.code, args.period, args.adjust, args.tail
                )
            )
            if args.json:
                _emit_json(result)
            else:
                print(result.markdown)
                if args.out:
                    args.out.write_text(result.markdown + "\n", encoding="utf-8")
        case "analysis-window-stats":
            result = asyncio.run(
                technical_workflow.get_kline_window_stats(
                    args.code, args.period, args.adjust, args.start, args.end, args.bars
                )
            )
            _emit_json(result) if args.json else print(result.markdown)
        case "analysis-level-distance":
            levels = _parse_levels(args.levels)
            result = asyncio.run(
                technical_workflow.get_price_level_distance(
                    args.code, levels, args.price, args.period, args.adjust
                )
            )
            _emit_json(result) if args.json else print(result.markdown)
        case "analysis-compare-performance":
            result = asyncio.run(
                technical_workflow.compare_relative_performance(
                    args.codes, args.period, args.adjust, args.start, args.end, args.bars
                )
            )
            _emit_json(result) if args.json else print(result.markdown)
        case "analysis-render-chart":
            _print_chart(
                render_chart(
                    args.code,
                    args.period,
                    args.adjust,
                    args.tail,
                    width=args.width,
                    height=args.height,
                    dark=not args.light,
                    show_volume=not args.no_volume,
                    show_macd=not args.no_macd,
                    output=args.out,
                )
            )
        case "portfolio-audit-document":
            result = portfolio_documents.audit_document_file(args.path)
            _emit_json(result) if args.json else print(result.markdown)
            return 0 if result.checks_passed else 1
        case "ledger-verify-integrity":
            result = ledger.verify_integrity()
            print(result.markdown)
            return 0 if result.checks_passed else 1
        case "ledger-get-snapshot":
            result = ledger.get_snapshot(as_of=args.as_of)
            if args.json:
                payload = json.loads(serialize_payload(result))
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(result.markdown)
        case "ledger-append-transactions":
            payload = _read_json_file(args.file, "ledger transactions JSON")
            if not isinstance(payload, list):
                raise InvalidInputError("ledger-append-transactions JSON file must contain a list")
            records = _validate_payload(_TRANSACTIONS_ADAPTER, payload, "ledger transactions")
            result = ledger.append_transactions(records)
            print(result.markdown)
        case "ledger-append-snapshot":
            payload = _read_json_file(args.file, "ledger snapshot JSON")
            if not isinstance(payload, dict):
                raise InvalidInputError("ledger-append-snapshot JSON file must contain an object")
            raw_positions = payload.get("positions")
            if not isinstance(raw_positions, list):
                raise InvalidInputError(
                    "ledger-append-snapshot JSON object must contain a positions list"
                )
            snapshot_id = payload.get("snapshot_id")
            if not isinstance(snapshot_id, str) or not snapshot_id:
                raise InvalidInputError("ledger-append-snapshot requires a non-empty snapshot_id")
            as_of_raw = payload.get("as_of")
            if not isinstance(as_of_raw, str):
                raise InvalidInputError("ledger-append-snapshot requires an ISO as_of date")
            try:
                as_of = Date.fromisoformat(as_of_raw)
            except ValueError as exc:
                raise InvalidInputError(f"invalid as_of date {as_of_raw!r}") from exc
            positions = _validate_payload(
                _SNAPSHOT_POSITIONS_ADAPTER, raw_positions, "ledger snapshot positions"
            )
            result = ledger.append_snapshot(
                snapshot_id=snapshot_id,
                as_of=as_of,
                positions=positions,
                document_hash=str(payload.get("document_hash", "")),
            )
            print(result.markdown)
        case "ledger-get-report":
            result = ledger.get_history_report(start=args.from_date, end=args.to_date)
            _emit_json(result) if args.json else print(result.markdown)
        case "ledger-backup-files":
            result = ledger.backup_files(args.out)
            print(result.markdown)
        case "ledger-build-baseline":
            result = portfolio_documents.build_baseline_from_document_file(
                args.doc,
                args.as_of,
                args.snapshot_id,
            )
            print(result.markdown)
        case "ledger-record-manual-reconciliation":
            result = ledger.record_manual_reconciliation(
                as_of=args.as_of,
                status=ReconciliationStatus(args.status),
                note=args.note,
                source=args.source,
            )
            print(result.markdown)
        case "ledger-check-document":
            result = portfolio_documents.reconcile_ledger_document_file(args.doc, as_of=args.as_of)
            _emit_json(result) if args.json else print(result.markdown)
            return 0 if result.checks_passed else 1
        case "portfolio-check-market-observations":
            observations = None
            if args.file:
                payload = _read_json_file(args.file, "market observations JSON")
                if not isinstance(payload, list):
                    raise InvalidInputError(
                        "portfolio-check-market-observations JSON file must contain a list"
                    )
                observations = _validate_payload(
                    _OBSERVATIONS_ADAPTER, payload, "market observations"
                )
            report, unresolved = asyncio.run(
                portfolio_documents.check_market_observations_for_document(
                    args.doc,
                    observations,
                    as_of=args.as_of,
                )
            )
            if args.json:
                payload = json.loads(serialize_payload(report))
                payload.pop("markdown", None)
                payload["unresolved"] = unresolved
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(report.markdown)
                if unresolved:
                    print("")
                    print("未取到外部观测：")
                    for item in unresolved:
                        print(f"- {item}")
            return 0 if report.checks_passed else 1
        case _:
            raise InvalidInputError(f"unknown command: {args.command!r}")
    return 0


def _parse_levels(raw: str) -> list[float]:
    try:
        return [float(item) for item in raw.split(",") if item.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"--levels must be numbers: {raw!r}") from exc


def _print_chart(result: ChartOutput) -> None:
    print(f"chart: {result.chart}")
    print(
        f"renderer: {result.renderer} | num_panels: {result.num_panels} | "
        f"num_bars: {result.num_bars} "
        f"({result.first_timestamp} → {result.last_timestamp})"
    )
    boll = f"BOLL({result.num_boll_period_bars},{result.boll_std:g})"
    print(f"BOLL: {boll} | volume: {result.volume} | MACD: {result.macd}")


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, run one command, and map domain errors to exit code 1."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except GoldenDuckieError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "main",
]
