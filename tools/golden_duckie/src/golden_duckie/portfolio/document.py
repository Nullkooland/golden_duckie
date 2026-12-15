"""Typed, parse-once view of the portfolio markdown document.

The markdown AST is parsed once per document, then shared by audit,
reconciliation, baseline construction and market-observation matching.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date as Date

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.core.markdown import (
    MarkdownTable,
    ParsedMarkdown,
    parse_inline_plain_text,
    parse_markdown_document,
)
from golden_duckie.core.types import SecID
from golden_duckie.portfolio.models import ObservationKind

DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_NUM_RE = re.compile(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?")
_PERCENT_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%")
_CODE_RE = re.compile(r"\b\d{1,3}\.[0-9A-Za-z]+\b")
_REALIZED_RE = re.compile(r"已实现亏损[^\d\-]{0,12}(-?[\d,]+(?:\.\d+)?)")


def plain_cell(cell: str) -> str:
    """Extract visible text from one markdown cell."""
    return parse_inline_plain_text(cell)


def _to_float(value: str) -> float | None:
    try:
        return float(value.replace(",", ""))
    except ValueError:
        return None


def parse_first_number(text: str) -> float | None:
    match = _NUM_RE.search(text)
    return _to_float(match.group(0)) if match else None


def parse_first_percent_ratio(text: str) -> float | None:
    match = _PERCENT_RE.search(text)
    if not match:
        return None
    value = _to_float(match.group(1))
    return value / 100.0 if value is not None else None


def normalize_label(label: str) -> str:
    text = plain_cell(label)
    text = re.sub(r"（[^）]*）", "", text)
    text = re.sub(r"\([^)]*\)", "", text)
    return re.sub(r"\s+", "", text).lower()


def extract_document_code(cell: str) -> tuple[SecID | None, str]:
    text = plain_cell(cell)
    match = _CODE_RE.search(text)
    if not match:
        return None, text.strip()
    raw_code = match.group(0)
    name = text.replace(raw_code, "").strip()
    try:
        code = parse_secid(raw_code)
    except ValueError:
        return None, text.strip()
    return code, name


def find_header(header: list[str], text: str) -> int | None:
    for index, cell in enumerate(header):
        if cell == text:
            return index
    for index, cell in enumerate(header):
        if text in cell:
            return index
    return None


@dataclass(frozen=True, slots=True)
class PortfolioDocumentQuote:
    kind: ObservationKind
    label: str
    secid: SecID | None
    value: float
    change_ratio: float | None
    line: int


@dataclass(frozen=True, slots=True)
class PortfolioDocument:
    """A markdown document parsed once with reusable table and text views."""

    raw: str
    parsed: ParsedMarkdown

    @classmethod
    def parse(cls, markdown: str) -> PortfolioDocument:
        return cls(raw=markdown, parsed=parse_markdown_document(markdown))

    @property
    def tables(self) -> list[MarkdownTable]:
        return self.parsed.tables

    @property
    def front_matter_fields(self) -> dict[str, str]:
        return self.parsed.front_matter_fields

    @property
    def plain_text(self) -> str:
        return self.parsed.plain_text

    def find_table(self, predicate: Callable[[list[str]], bool]) -> MarkdownTable | None:
        for table in self.parsed.tables:
            header = [plain_cell(cell) for cell in table.header]
            if predicate(header):
                return table
        return None

    def date_and_intraday(self) -> tuple[Date | None, bool]:
        raw = self.front_matter_fields.get("data_as_of", "")
        if not raw:
            match = re.search(r"数据截至[^\d]*(\d{4}-\d{2}-\d{2})", self.plain_text)
            raw = match.group(1) if match else ""
        date_match = DATE_RE.search(raw)
        document_date = Date.fromisoformat(date_match.group(1)) if date_match else None
        intraday = any(word in raw for word in ("午间", "盘中", "上午", "下午"))
        return document_date, intraday

    def realized_pnl(self) -> float | None:
        match = _REALIZED_RE.search(self.plain_text)
        if not match:
            return None
        return _to_float(match.group(1))

    def quotes(self) -> list[PortfolioDocumentQuote]:
        """Parse market, stock-watch and fund-detail numeric rows."""
        quotes: list[PortfolioDocumentQuote] = []
        for table in self.parsed.tables:
            header = [plain_cell(cell) for cell in table.header]
            if not header:
                continue
            if any(key in header[0] for key in ("A 股", "贵金属", "商品", "汇率")) or any(
                key in header[0] for key in ("A股", "贵金属", "商品", "汇率")
            ):
                for line_no, cells in table.rows:
                    if len(cells) < 3:
                        continue
                    label = plain_cell(cells[0])
                    value = parse_first_number(cells[1])
                    if not label or value is None:
                        continue
                    quotes.append(
                        PortfolioDocumentQuote(
                            kind=ObservationKind.MARKET,
                            label=label,
                            secid=None,
                            value=value,
                            change_ratio=parse_first_percent_ratio(cells[2]),
                            line=line_no,
                        )
                    )
                continue
            if header[0] == "标的" and "现价" in header:
                price_idx = header.index("现价")
                for line_no, cells in table.rows:
                    if len(cells) <= price_idx:
                        continue
                    code, name = extract_document_code(cells[0])
                    value = parse_first_number(cells[price_idx])
                    if code is None or value is None:
                        continue
                    quotes.append(
                        PortfolioDocumentQuote(
                            kind=ObservationKind.STOCK,
                            label=name,
                            secid=code,
                            value=value,
                            change_ratio=None,
                            line=line_no,
                        )
                    )
                continue
            if (
                header[0] == "基金"
                and "份额" in header
                and "净值" in header
                and "赎回份额" not in header
                and "对应净值" not in header
            ):
                nav_idx = header.index("净值")
                for line_no, cells in table.rows:
                    if len(cells) <= nav_idx:
                        continue
                    code, name = extract_document_code(cells[0])
                    value = parse_first_number(cells[nav_idx])
                    if code is None or value is None:
                        continue
                    quotes.append(
                        PortfolioDocumentQuote(
                            kind=ObservationKind.FUND,
                            label=name,
                            secid=code,
                            value=value,
                            change_ratio=None,
                            line=line_no,
                        )
                    )
        return quotes


__all__ = [
    "DATE_RE",
    "PortfolioDocument",
    "PortfolioDocumentQuote",
    "extract_document_code",
    "find_header",
    "normalize_label",
    "parse_first_number",
    "parse_first_percent_ratio",
    "plain_cell",
]
