"""PDF text extraction helpers backed by pdf_oxide."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pdf_oxide import PdfDocument, PdfOxideError

from golden_duckie.core.errors import PdfParseError

_WHITESPACE = re.compile(r"\s+")
_DEFAULT_EXCERPT_CHARS: int = 600
_EXCERPT_PAGES: int = 3


@dataclass(frozen=True, slots=True)
class PdfExcerpt:
    """Summary extraction result for one PDF document."""

    num_pages: int
    excerpt: str


def _normalize_text(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _slice_around(text: str, keyword: str | None, max_num_chars: int) -> str:
    if keyword is not None and keyword != "":
        position = text.lower().find(keyword.lower())
        if position >= 0:
            start = max(position - max_num_chars // 2, 0)
            end = min(start + max_num_chars, len(text))
            start = max(end - max_num_chars, 0)
            snippet = text[start:end].strip()
            return ("…" if start > 0 else "") + snippet + ("…" if end < len(text) else "")
    return text[:max_num_chars] + ("…" if len(text) > max_num_chars else "")


def extract_excerpt(
    pdf_path: Path,
    *,
    keyword: str | None = None,
    max_num_chars: int = _DEFAULT_EXCERPT_CHARS,
) -> PdfExcerpt:
    """Extract page count and a text excerpt from a PDF.

    When ``keyword`` is given, the matching page is extracted and the excerpt
    is centred on the first hit; otherwise the first few pages are used.
    """
    num_pages = 0
    pages: list[str] = []
    try:
        with PdfDocument(pdf_path) as document:
            num_pages = int(document.page_count)
            if keyword is not None and keyword != "":
                matches = document.search(
                    keyword,
                    case_insensitive=True,
                    literal=True,
                    max_results=1,
                )
                if matches:
                    page_index = int(matches[0].get("page", 0))
                    if 0 <= page_index < num_pages:
                        pages.append(document.extract_text(page_index, extract_tables=False))
            if not pages:
                for page_index in range(min(num_pages, _EXCERPT_PAGES)):
                    pages.append(document.extract_text(page_index, extract_tables=False))
    except (PdfOxideError, OSError, ValueError) as exc:
        raise PdfParseError(f"failed to parse PDF {pdf_path.name}: {exc}", path=pdf_path) from exc
    text = _normalize_text("\n".join(pages))
    if not text:
        raise PdfParseError(f"PDF {pdf_path.name} has no extractable text layer.", path=pdf_path)
    return PdfExcerpt(
        num_pages=num_pages,
        excerpt=_slice_around(text, keyword, max_num_chars),
    )


def extract_full_text(pdf_path: Path) -> tuple[int, str]:
    """Return (num_pages, full plain text) for a PDF."""
    num_pages = 0
    text = ""
    try:
        with PdfDocument(pdf_path) as document:
            num_pages = int(document.page_count)
            text = document.to_plain_text_all(parallel=True)
    except (PdfOxideError, OSError, ValueError) as exc:
        raise PdfParseError(f"failed to parse PDF {pdf_path.name}: {exc}", path=pdf_path) from exc
    return num_pages, _normalize_text(text)


__all__ = ["PdfExcerpt", "extract_excerpt", "extract_full_text"]
