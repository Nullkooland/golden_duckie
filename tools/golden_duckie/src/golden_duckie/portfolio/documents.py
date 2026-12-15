"""File-oriented portfolio use cases shared by the MCP server and CLI."""

import asyncio
from datetime import date as Date
from pathlib import Path

from golden_duckie.core.errors import DatasetNotFoundError, InvalidInputError
from golden_duckie.core.http import HttpState
from golden_duckie.portfolio import audit, baseline, market_fetch, reconcile
from golden_duckie.portfolio.models import MarketObservation
from golden_duckie.portfolio.presenters.responses import (
    DocumentAuditView,
    LedgerBaselineView,
    ReconciliationReportView,
)


def read_document_text(path: Path) -> str:
    """Read one local markdown document in UTF-8."""
    try:
        return path.expanduser().read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise DatasetNotFoundError(f"portfolio document not found: {path}") from exc
    except OSError as exc:
        raise DatasetNotFoundError(f"portfolio document unreadable: {path}: {exc}") from exc


def audit_document_file(path: Path) -> DocumentAuditView:
    """Audit one portfolio markdown file."""
    return audit.check_document(read_document_text(path))


def reconcile_ledger_document_file(
    path: Path, as_of: Date | None = None
) -> ReconciliationReportView:
    """Reconcile one portfolio markdown file against the ledger snapshot."""
    return reconcile.check_ledger_document(read_document_text(path), as_of)


def build_baseline_from_document_file(
    path: Path,
    as_of: Date,
    snapshot_id: str | None = None,
) -> LedgerBaselineView:
    """Build a ledger baseline from one portfolio markdown file."""
    return baseline.build_from_document(read_document_text(path), as_of, snapshot_id)


async def check_market_observations_for_document(
    path: Path,
    observations: list[MarketObservation] | None = None,
    as_of: Date | None = None,
    *,
    state: HttpState | None = None,
) -> tuple[ReconciliationReportView, list[str]]:
    """Reconcile a portfolio document with supplied or fetched observations."""
    markdown = await asyncio.to_thread(read_document_text, path)
    unresolved: list[str] = []
    if observations is None:
        document_date, _ = reconcile.parse_document_date_and_intraday(markdown)
        target = as_of or document_date
        if target is None:
            raise InvalidInputError("cannot determine the document data date; pass as_of")
        observations, unresolved = await market_fetch.fetch_observations(
            markdown, target, state=state
        )
    report = await asyncio.to_thread(reconcile.check_market_observations, markdown, observations)
    return report, unresolved


__all__ = [
    "audit_document_file",
    "build_baseline_from_document_file",
    "check_market_observations_for_document",
    "read_document_text",
    "reconcile_ledger_document_file",
]
