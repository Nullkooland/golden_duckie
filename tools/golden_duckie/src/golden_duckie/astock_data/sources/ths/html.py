"""Tonghuashun F10 HTML table parsing helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import override

from golden_duckie.core.parse import (
    parse_float,
)


@dataclass(slots=True)
class _TableBuilder:
    caption_parts: list[str] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    row: list[tuple[str, bool]] | None = None
    cell: list[str] | None = None
    cell_is_header: bool = False
    in_caption: bool = False


@dataclass(frozen=True, slots=True)
class _HtmlTable:
    caption: str
    headers: list[str]
    rows: list[list[str]]


class _HtmlTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[_HtmlTable] = []
        self._stack: list[_TableBuilder] = []

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        _ = attrs
        if tag == "table":
            self._stack.append(_TableBuilder())
            return
        if not self._stack:
            return
        state = self._stack[-1]
        if tag == "caption":
            state.in_caption = True
        elif tag == "tr":
            state.row = []
        elif tag in ("th", "td"):
            state.cell = []
            state.cell_is_header = tag == "th"
        elif tag == "br" and state.cell is not None:
            state.cell.append(" ")

    @override
    def handle_data(self, data: str) -> None:
        if not self._stack:
            return
        state = self._stack[-1]
        if state.in_caption:
            state.caption_parts.append(data)
        if state.cell is not None:
            state.cell.append(data)

    @override
    def handle_endtag(self, tag: str) -> None:
        if not self._stack:
            return
        state = self._stack[-1]
        if tag == "table":
            if state.row is not None and len(state.row) > 0:
                state.rows.append([text for text, _ in state.row])
            caption = " ".join("".join(state.caption_parts).split())
            self.tables.append(_HtmlTable(caption=caption, headers=state.headers, rows=state.rows))
            self._stack.pop()
            return
        if tag == "caption":
            state.in_caption = False
        elif tag in ("th", "td") and state.cell is not None:
            text = " ".join("".join(state.cell).split())
            if state.row is not None:
                state.row.append((text, state.cell_is_header))
            state.cell = None
        elif tag == "tr" and state.row is not None:
            if state.row:
                if all(is_header for _, is_header in state.row) and not state.headers:
                    state.headers = [text for text, _ in state.row]
                elif not all(not text for text, _ in state.row):
                    state.rows.append([text for text, _ in state.row])
            state.row = None


def _parse_html_tables(text: str) -> list[_HtmlTable]:
    parser = _HtmlTableParser()
    parser.feed(text)
    return parser.tables


def _html_name(text: str) -> str | None:
    match = re.search(r"<title>(.*?)</title>", text, re.S)
    if match is None:
        return None
    title = " ".join(match.group(1).split())
    name = title.split("(", 1)[0].strip()
    return name or None


def _clean_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return None if text in {"", "-", "--", "—"} else text


def _header_index(headers: list[str], names: tuple[str, ...]) -> int | None:
    for index, header in enumerate(headers):
        if any(name in header for name in names):
            return index
    return None


def _cell(row: list[str], index: int | None) -> str | None:
    if index is None or index >= len(row):
        return None
    return _clean_text(row[index])


def _scaled_100m(value: object) -> float | None:
    number = parse_float(_clean_text(value))
    return None if number is None else round(number * 1e8, 2)


__all__ = [
    "_HtmlTable",
    "_HtmlTableParser",
    "_TableBuilder",
    "_cell",
    "_clean_text",
    "_header_index",
    "_html_name",
    "_parse_html_tables",
    "_scaled_100m",
]
