"""Document parsing helpers for portfolio reconciliation."""

from collections.abc import Callable
from datetime import date as Date

from golden_duckie.core.format import format_significant
from golden_duckie.core.markdown import MarkdownTable as _Table
from golden_duckie.core.rounding import BOUNDARY_EPS
from golden_duckie.core.types import SecID
from golden_duckie.portfolio.document import (
    PortfolioDocument,
    PortfolioDocumentQuote,
    extract_document_code,
    find_header,
    normalize_label,
    parse_first_number,
    parse_first_percent_ratio,
)
from golden_duckie.portfolio.models import (
    FindingSeverity,
    ReconcileFinding,
)


def _to_float(value: str) -> float | None:
    return parse_first_number(value)


def _first_number(text: str) -> float | None:
    return parse_first_number(text)


def _first_ratio(text: str) -> float | None:
    return parse_first_percent_ratio(text)


def _document_realized_pnl(markdown: str) -> float | None:
    """Parse the document's cumulative realized PnL number when stated."""
    return PortfolioDocument.parse(markdown).realized_pnl()


def _normalize_label(label: str) -> str:
    return normalize_label(label)


def _extract_code(cell: str) -> tuple[SecID | None, str]:
    return extract_document_code(cell)


def parse_document_date_and_intraday(markdown: str) -> tuple[Date | None, bool]:
    return PortfolioDocument.parse(markdown).date_and_intraday()


def parse_document_quotes(markdown: str) -> list[PortfolioDocumentQuote]:
    """Parse market, stock-watch and fund-detail numeric rows from the document."""
    return PortfolioDocument.parse(markdown).quotes()


def _find_table(markdown: str, predicate: Callable[[list[str]], bool]) -> _Table | None:
    return PortfolioDocument.parse(markdown).find_table(predicate)


def _find_header(header: list[str], text: str) -> int | None:
    return find_header(header, text)


def _add_finding(
    findings: list[ReconcileFinding],
    finding_code: str,
    severity: FindingSeverity,
    message: str,
) -> None:
    findings.append(ReconcileFinding(finding_code=finding_code, severity=severity, message=message))


def _compare_document_value(
    findings: list[ReconcileFinding],
    finding_code: str,
    label: str,
    doc_value: float,
    ledger_value: float,
    tolerance: float,
) -> int:
    difference = doc_value - ledger_value
    if abs(difference) > tolerance + BOUNDARY_EPS:
        _add_finding(
            findings,
            finding_code,
            FindingSeverity.ERROR,
            f"{label}：文档 {format_significant(doc_value)} ≠ 账本 "
            f"{format_significant(ledger_value)}（差 {format_significant(difference)}）",
        )
    return 1
