"""Strict workflow: web search -> CNINFO lookup -> PDF enrichment."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import date as Date
from pathlib import Path

import pytest

from golden_duckie.astock_data.models import (
    AnnouncementEvidence,
    AnnouncementPdf,
    AnnouncementPdfStatus,
    StockAnnouncementRecord,
    StockAnnouncements,
)
from golden_duckie.core.errors import UpstreamError
from golden_duckie.core.types import MarketType, SecID
from golden_duckie.core.web_search import SearchHit, SearchResponse
from golden_duckie.workflows import announcements as workflow

SECID = SecID(MarketType.SH, "600096")


def _row(
    announcement_id: str = "123",
    title: str = "云天化关于参股公司投资建设项目的公告",
) -> StockAnnouncementRecord:
    return StockAnnouncementRecord(
        date=Date(2026, 5, 16),
        title=title,
        category="公告",
        summary=None,
        url="https://www.cninfo.com.cn/new/disclosure/detail?annoId=123",
        pdf_url="https://static.cninfo.com.cn/finalpage/2026-05-16/123.PDF",
        announcement_id=announcement_id,
    )


def test_candidate_keywords_strip_prefix_and_keep_title_fragment() -> None:
    keywords = workflow._candidate_keywords(
        "云天化:云天化关于参股公司投资建设项目的公告 _ 云天化(600096) _ 公告正文",
        "云天化",
    )
    assert keywords[0] == "关于参股公司投资建设项目的公告"
    assert "参股公司投资建设项目" in keywords


def test_build_search_query_keeps_date_filters_within_limit() -> None:
    query = workflow._build_search_query(
        "云天化",
        "参股公司投资建设项目 " * 10,
        Date(2026, 5, 1),
        Date(2026, 5, 31),
    )
    assert query.startswith("after:2026-05-01 before:2026-05-31 云天化 ")
    assert len(query) <= 128


def test_workflow_chains_search_cninfo_and_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, object] = {}

    class FakeClient:
        async def search(
            self,
            query: object,
            count: int,
            **kwargs: object,
        ) -> SearchResponse:
            calls["search"] = (str(query), count)
            hit = SearchHit(
                title="云天化:云天化关于参股公司投资建设项目的公告",
                url="https://example.com/announcement",
                snippet="项目公告",
                summary=None,
                site_name="example",
                date=Date(2026, 5, 16),
                authority=4.0,
                rerank_score=2.5,
            )
            return SearchResponse(
                query=str(query),
                num_results_requested=count,
                num_results=1,
                hits=[hit],
                markdown="",
            )

    async def fake_get_announcements(
        secid: SecID,
        *,
        keyword: str | None = None,
        **kwargs: object,
    ) -> StockAnnouncements:
        calls["cninfo"] = (keyword, kwargs)
        row = _row() if keyword is not None and "参股公司投资建设项目" in keyword else None
        rows = [row] if row is not None else []
        return StockAnnouncements(
            ok=True,
            secid=secid,
            name="云天化",
            source="cninfo",
            num_announcements_returned=len(rows),
            num_announcements_total=len(rows),
            announcements=rows,
        )

    async def fake_enrich(
        secid: SecID,
        rows: Sequence[StockAnnouncementRecord],
        *,
        keyword: str | None = None,
        max_num_pdfs: int = 3,
        max_num_chars: int = 600,
    ) -> list[StockAnnouncementRecord]:
        _ = secid
        calls["enrich"] = (keyword, max_num_pdfs, max_num_chars)
        return [
            replace(
                row,
                pdf=AnnouncementPdf(
                    status=AnnouncementPdfStatus.OK,
                    path=Path(f"/tmp/{row.announcement_id}.pdf"),
                    num_pages=8,
                    excerpt="项目总投资估算816,940.95万元",
                ),
            )
            for row in rows
        ]

    monkeypatch.setattr(workflow, "_company_name", lambda _secid: "云天化")
    monkeypatch.setattr(workflow, "get_client", lambda: FakeClient())
    monkeypatch.setattr(workflow, "get_announcements", fake_get_announcements)
    monkeypatch.setattr(workflow, "enrich_announcements", fake_enrich)

    view = asyncio.run(
        workflow.search_announcement_evidence(
            SECID,
            "参股公司投资建设项目",
            start_date=Date(2026, 5, 1),
            end_date=Date(2026, 5, 31),
            metric_keyword="项目总投资",
            max_num_results=2,
        )
    )
    assert isinstance(view, AnnouncementEvidence)
    assert view.search_status == "used"
    assert view.num_announcements_returned == 1
    pdf = view.announcements[0].pdf
    assert isinstance(pdf, AnnouncementPdf)
    assert pdf.status is AnnouncementPdfStatus.OK
    assert pdf.num_pages == 8
    assert pdf.excerpt is not None and "816,940.95" in pdf.excerpt
    assert "after:" in str(calls["search"])
    assert calls["enrich"] == ("项目总投资", 2, 600)
    assert "公告证据检索" in view.markdown


def test_workflow_falls_back_to_cninfo_when_web_search_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, object] = {}

    class FailingClient:
        async def search(
            self,
            query: object,
            count: int,
            **kwargs: object,
        ) -> SearchResponse:
            _ = query, count, kwargs
            raise UpstreamError("search unavailable")

    async def fake_get_announcements(
        secid: SecID,
        *,
        keyword: str | None = None,
        **kwargs: object,
    ) -> StockAnnouncements:
        _ = kwargs
        calls["keyword"] = keyword
        return StockAnnouncements(
            ok=True,
            secid=secid,
            name="云天化",
            source="cninfo",
            num_announcements_returned=1,
            num_announcements_total=1,
            announcements=[_row()],
        )

    async def fake_enrich(
        secid: SecID,
        rows: Sequence[StockAnnouncementRecord],
        **kwargs: object,
    ) -> list[StockAnnouncementRecord]:
        _ = secid, kwargs
        return list(rows)

    monkeypatch.setattr(workflow, "_company_name", lambda _secid: "云天化")
    monkeypatch.setattr(workflow, "get_client", lambda: FailingClient())
    monkeypatch.setattr(workflow, "get_announcements", fake_get_announcements)
    monkeypatch.setattr(workflow, "enrich_announcements", fake_enrich)

    view = asyncio.run(
        workflow.search_announcement_evidence(
            SECID,
            "参股公司投资建设项目",
            start_date=Date(2026, 5, 1),
            end_date=Date(2026, 5, 31),
        )
    )
    assert view.search_status == "failed"
    assert "search unavailable" in (view.search_warning or "")
    assert calls["keyword"] == "参股公司投资建设项目"
    assert view.num_announcements_returned == 1
