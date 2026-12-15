"""Markdown parsing and rendering backed by :mod:`mistune`.

Tool outputs and portfolio documents are markdown. This module centralizes
parsing (front-matter, headings, tables, inline formatting, plain text) and
structured rendering so callers never hand-roll markdown syntax or parse raw
lines themselves.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import mistune
from mistune.block_parser import BlockParser, BlockState
from mistune.inline_parser import InlineState
from mistune.plugins.table import (
    NP_TABLE_PATTERN,
    TABLE_PATTERN,
    _process_thead,
    _split_table_cells,
    _strip_pipe_table_row,
    parse_nptable,
)
from mistune.renderers.markdown import MarkdownRenderer

Token = dict[str, Any]
_CELL_ALIGNMENTS: frozenset[str] = frozenset(["left", "center", "right", "none"])


@dataclass(frozen=True, slots=True)
class MarkdownTable:
    """A parsed pipe table with plain-text cells and 1-based source line numbers."""

    line: int
    header: list[str]
    rows: list[tuple[int, list[str]]]


@dataclass(frozen=True, slots=True)
class ParsedMarkdown:
    """Front matter, tables and visible text extracted from one AST parse."""

    front_matter: str | None
    front_matter_fields: dict[str, str]
    tables: list[MarkdownTable]
    plain_text: str


def _line_number(src: str, pos: int) -> int:
    return src.count("\n", 0, pos) + 1


def _with_line(
    parser: Callable[[BlockParser, re.Match[str], BlockState], int | None],
    block: BlockParser,
    m: re.Match[str],
    state: BlockState,
) -> int | None:
    line = _line_number(state.src, state.cursor)
    before = len(state.tokens)
    pos = parser(block, m, state)
    if pos is not None and len(state.tokens) > before:
        token = state.tokens[-1]
        if token.get("type") == "table":
            attrs = dict(token.get("attrs", {}))
            attrs["line"] = line
            token["attrs"] = attrs
    return pos


def _parse_pipe_table(_block: BlockParser, m: re.Match[str], state: BlockState) -> int | None:
    pos = m.end()
    header = _strip_pipe_table_row(m.group(0))
    if header is None:
        return None
    align_line = state.get_line(pos)
    align = _strip_pipe_table_row(align_line)
    if align is None:
        return None
    thead, aligns = _process_thead(header, align)
    if thead is None or not thead or aligns is None:
        return None
    pos += len(align_line)
    rows: list[Token] = []
    while pos < state.cursor_max:
        line = state.get_line(pos)
        text = _strip_pipe_table_row(line)
        if text is None:
            break
        cells = _split_table_cells(text)
        rows.append(
            {
                "type": "table_row",
                "children": [
                    {
                        "type": "table_cell",
                        "text": cell.strip(),
                        "attrs": {
                            "align": aligns[index] if index < len(aligns) else None,
                            "head": False,
                        },
                    }
                    for index, cell in enumerate(cells)
                ],
            }
        )
        pos += len(line)
    children = [thead, {"type": "table_body", "children": rows}]
    state.append_token({"type": "table", "children": children})
    return pos


def _parse_table_with_line(_block: BlockParser, m: re.Match[str], state: BlockState) -> int | None:
    return _with_line(_parse_pipe_table, _block, m, state)


def _parse_nptable_with_line(
    _block: BlockParser, m: re.Match[str], state: BlockState
) -> int | None:
    return _with_line(parse_nptable, _block, m, state)


def _parse_front_matter(_block: BlockParser, m: re.Match[str], state: BlockState) -> int | None:
    if state.cursor != 0:
        return None
    pos = state.find_line_end_at(m.end())
    while pos < state.cursor_max:
        end = state.find_line_end_at(pos)
        line = state.src[pos:end].strip()
        if line == "---":
            raw = state.src[m.end() : pos].strip("\n")
            state.append_token({"type": "front_matter", "raw": raw})
            return end
        pos = end
    return None


def _markdown_plugin(md: mistune.Markdown) -> None:
    md.block.register(
        "front_matter",
        r"^---[ \t]*$",
        _parse_front_matter,
        before="setex_heading",
    )
    md.block.register("table", TABLE_PATTERN, _parse_table_with_line, before="paragraph")
    md.block.register("nptable", NP_TABLE_PATTERN, _parse_nptable_with_line, before="paragraph")


_PARSER = mistune.create_markdown(
    renderer=None,
    plugins=[_markdown_plugin, "strikethrough"],
)
_RENDERER = MarkdownRenderer()


def _parse_markdown(text: str) -> list[Token]:
    """Parse markdown text into mistune AST tokens."""
    tokens = _PARSER(text)
    if not isinstance(tokens, list):
        raise TypeError("mistune AST parser returned a non-list result")
    return tokens


def _parse_inline(text: str) -> list[Token]:
    """Parse inline markdown into mistune inline tokens."""
    state = InlineState({"ref_links": {}})
    state.src = text
    return _PARSER.inline.parse(state)


def _inline_plain(tokens: Sequence[Token]) -> str:
    """Flatten mistune inline tokens to their visible plain text."""
    parts: list[str] = []
    for token in tokens:
        kind = token.get("type")
        children = token.get("children")
        if isinstance(children, list):
            parts.append(_inline_plain(children))
            continue
        if kind == "codespan":
            parts.append(str(token.get("raw", "")))
        elif kind in {"text", "inline_html", "linebreak", "softbreak"}:
            raw = token.get("raw", "")
            parts.append(str(raw))
        else:
            raw = token.get("raw", token.get("text", ""))
            parts.append(str(raw))
    return "".join(parts)


def parse_inline_plain_text(text: str) -> str:
    """Parse inline markdown and return its visible plain text."""
    return _inline_plain(_parse_inline(text)).strip()


def _cell_text(cell: Token) -> str:
    children = cell.get("children")
    if isinstance(children, list):
        return _inline_plain(children).strip()
    return str(cell.get("text", cell.get("raw", ""))).strip()


def _tables_from_tokens(tokens: Sequence[Token]) -> list[MarkdownTable]:
    tables: list[MarkdownTable] = []

    def visit(items: Sequence[Token]) -> None:
        for token in items:
            if token.get("type") == "table":
                children = token.get("children", [])
                head = children[0] if children else {}
                body = children[1] if len(children) > 1 else {}
                header = [_cell_text(cell) for cell in head.get("children", [])]
                attrs = token.get("attrs") or {}
                line = int(attrs.get("line", 1))
                rows: list[tuple[int, list[str]]] = []
                row_offset = 2
                for row in body.get("children", []):
                    cells = [_cell_text(cell) for cell in row.get("children", [])]
                    rows.append((line + row_offset, cells))
                    row_offset += 1
                tables.append(MarkdownTable(line=line, header=header, rows=rows))
            nested = token.get("children")
            if isinstance(nested, list) and token.get("type") != "table":
                visit(nested)

    visit(tokens)
    return tables


def _front_matter_from_tokens(tokens: Sequence[Token]) -> str | None:
    for token in tokens:
        if token.get("type") == "front_matter":
            raw = token.get("raw")
            return str(raw) if raw is not None else None
    return None


def _front_matter_fields(raw: str | None) -> dict[str, str]:
    if raw is None:
        return {}
    fields: dict[str, str] = {}
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def _plain_text_from_tokens(tokens: Sequence[Token]) -> str:
    pieces: list[str] = []

    def visit(items: Sequence[Token]) -> None:
        for token in items:
            kind = token.get("type")
            if kind == "front_matter":
                continue
            children = token.get("children")
            if isinstance(children, list):
                if kind in {"table_cell", "table_row", "table_head", "table_body"}:
                    visit(children)
                else:
                    if pieces and not pieces[-1].endswith("\n"):
                        pieces.append("\n")
                    visit(children)
                    pieces.append("\n")
                continue
            raw = token.get("raw")
            if raw is not None:
                pieces.append(str(raw))
            text = token.get("text")
            if text is not None and raw is None:
                pieces.append(str(text))
            if (
                kind
                in {
                    "paragraph",
                    "heading",
                    "block_text",
                    "block_quote",
                    "list_item",
                    "table_row",
                }
                and pieces
                and not pieces[-1].endswith("\n")
            ):
                pieces.append("\n")

    visit(tokens)
    return "".join(pieces).strip()


def parse_markdown_document(markdown: str) -> ParsedMarkdown:
    """Parse front matter, tables and visible text from one Mistune AST pass."""
    tokens = _parse_markdown(markdown)
    front_matter = _front_matter_from_tokens(tokens)
    return ParsedMarkdown(
        front_matter=front_matter,
        front_matter_fields=_front_matter_fields(front_matter),
        tables=_tables_from_tokens(tokens),
        plain_text=_plain_text_from_tokens(tokens),
    )


def extract_tables(markdown: str) -> list[MarkdownTable]:
    """Extract all pipe tables from markdown via mistune's AST."""
    return _tables_from_tokens(_parse_markdown(markdown))


def extract_front_matter(markdown: str) -> str | None:
    """Return the leading YAML front-matter body, or ``None`` when absent."""
    return _front_matter_from_tokens(_parse_markdown(markdown))


def parse_front_matter_fields(markdown: str) -> dict[str, str]:
    """Parse simple ``key: value`` lines from the front-matter block."""
    return _front_matter_fields(extract_front_matter(markdown))


def parse_document_plain_text(markdown: str) -> str:
    """Flatten the whole document AST to visible text lines."""
    return _plain_text_from_tokens(_parse_markdown(markdown))


class MarkdownBuilder:
    """Build mistune AST tokens and render them with ``MarkdownRenderer``."""

    def __init__(self) -> None:
        self._tokens: list[Token] = []

    def heading(self, text: str, level: int = 1) -> MarkdownBuilder:
        self._tokens.append(
            {
                "type": "heading",
                "children": _parse_inline(text),
                "attrs": {"level": max(1, min(6, level))},
                "style": "atx",
            }
        )
        return self

    def paragraph(self, text: str) -> MarkdownBuilder:
        self._tokens.append({"type": "paragraph", "children": _parse_inline(text)})
        return self

    def quote(self, text: str) -> MarkdownBuilder:
        self._tokens.append(
            {
                "type": "block_quote",
                "children": [{"type": "paragraph", "children": _parse_inline(text)}],
            }
        )
        return self

    def bullets(self, items: Sequence[str]) -> MarkdownBuilder:
        self._tokens.append(
            {
                "type": "list",
                "children": [
                    {
                        "type": "list_item",
                        "children": [{"type": "block_text", "children": _parse_inline(item)}],
                    }
                    for item in items
                ],
                "tight": True,
                "bullet": "-",
                "attrs": {"depth": 0, "ordered": False},
            }
        )
        return self

    def ordered(self, items: Sequence[str]) -> MarkdownBuilder:
        self._tokens.append(
            {
                "type": "list",
                "children": [
                    {
                        "type": "list_item",
                        "children": [{"type": "block_text", "children": _parse_inline(item)}],
                    }
                    for item in items
                ],
                "tight": True,
                "bullet": ".",
                "attrs": {"depth": 0, "ordered": True},
            }
        )
        return self

    def table(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        aligns: Sequence[str | None] | None = None,
    ) -> MarkdownBuilder:
        align_values = list(aligns) if aligns is not None else [None] * len(headers)
        if len(align_values) != len(headers):
            raise ValueError("table aligns must match header width")

        def cell(text: str, align: str | None, *, head: bool) -> Token:
            normalized = align if align in _CELL_ALIGNMENTS else None
            return {
                "type": "table_cell",
                "children": _parse_inline(text),
                "attrs": {"align": normalized, "head": head},
            }

        head_row = {
            "type": "table_head",
            "children": [
                cell(text, align_values[index], head=True) for index, text in enumerate(headers)
            ],
        }
        body_rows = {
            "type": "table_body",
            "children": [
                {
                    "type": "table_row",
                    "children": [
                        cell(
                            text,
                            align_values[index] if index < len(align_values) else None,
                            head=False,
                        )
                        for index, text in enumerate(row)
                    ],
                }
                for row in rows
            ],
        }
        self._tokens.append({"type": "table", "children": [head_row, body_rows]})
        return self

    def code_block(self, code: str, info: str = "") -> MarkdownBuilder:
        token: Token = {"type": "block_code", "raw": code, "style": "fenced", "marker": "```"}
        if info:
            token["attrs"] = {"info": info}
        self._tokens.append(token)
        return self

    def thematic_break(self) -> MarkdownBuilder:
        self._tokens.append({"type": "thematic_break"})
        return self

    def extend_markdown(self, markdown: str) -> MarkdownBuilder:
        """Append an already-rendered markdown fragment as parsed AST blocks."""
        self._tokens.extend(_parse_markdown(markdown))
        return self

    def render(self) -> str:
        state = _PARSER.block.state_cls()
        state.env = {"ref_links": {}}
        return str(_RENDERER(self._tokens, state)).rstrip("\n")


__all__ = [
    "MarkdownBuilder",
    "MarkdownTable",
    "ParsedMarkdown",
    "extract_front_matter",
    "extract_tables",
    "parse_document_plain_text",
    "parse_front_matter_fields",
    "parse_inline_plain_text",
    "parse_markdown_document",
]
