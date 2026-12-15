"""Announcement PDF cache paths and pdf_oxide excerpt extraction."""

from collections.abc import Iterator
from datetime import date as Date
from pathlib import Path

import pytest
from pdf_oxide import Pdf

from golden_duckie.astock_data.storage.stock import announcements as announcement_storage
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.pdf import extract_excerpt, extract_full_text
from golden_duckie.core.types import MarketType, SecID

SECID = SecID(MarketType.SH, "600096")


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path))
    reset_settings_cache()
    yield tmp_path
    reset_settings_cache()


def test_announcement_pdf_path_uses_stock_quarter_title(data_dir: Path) -> None:
    path = announcement_storage.announcement_pdf_path(
        SECID,
        Date(2026, 12, 2),
        "关于云天化/某某事项的决定",
    )
    assert path == (
        data_dir
        / "stock"
        / "1.600096"
        / "announcements"
        / "2026Q4"
        / "关于云天化_某某事项的决定.pdf"
    )


def test_extract_excerpt_reads_text_and_centres_keyword(tmp_path: Path) -> None:
    pdf_path = tmp_path / "sample.pdf"
    Pdf.from_markdown(
        "# Acquisition Notice\n\nThe company agrees to acquire the target "
        "for a consideration of CNY 10 million, subject to appraisal."
    ).save(str(pdf_path))

    result = extract_excerpt(pdf_path, max_num_chars=80)
    assert result.num_pages >= 1
    assert "Acquisition Notice" in result.excerpt

    keyword_result = extract_excerpt(pdf_path, keyword="consideration", max_num_chars=40)
    assert "consideration" in keyword_result.excerpt


def test_extract_excerpt_finds_case_insensitive_keyword_on_later_page(tmp_path: Path) -> None:
    pdf_path = tmp_path / "multi_page.pdf"
    filler = "\n\n".join(
        f"Filler paragraph {index}. " + "lorem ipsum dolor sit amet " * 12 for index in range(80)
    )
    Pdf.from_markdown(filler + "\n\nThe Consideration is CNY 10 million.").save(str(pdf_path))

    result = extract_excerpt(pdf_path, keyword="consideration", max_num_chars=80)
    assert result.num_pages > 3
    assert "Consideration" in result.excerpt

    num_pages, text = extract_full_text(pdf_path)
    assert num_pages == result.num_pages
    assert "Consideration" in text
