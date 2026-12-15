"""Workflow: web search -> CNINFO announcement search -> cached PDF excerpt."""

from __future__ import annotations

import asyncio
import re
from datetime import date as Date
from datetime import timedelta as TimeDelta

from golden_duckie.astock_data import stock_docs
from golden_duckie.astock_data.limits import (
    MAX_NUM_ANNOUNCEMENT_RESULTS,
    MAX_NUM_ANNOUNCEMENT_SEARCH_RESULTS,
    MAX_NUM_PDF_EXCERPT_CHARS,
    MIN_NUM_PDF_EXCERPT_CHARS,
)
from golden_duckie.astock_data.models import (
    AnnouncementEvidence,
    AnnouncementSearchHit,
    AnnouncementSearchStatus,
    StockAnnouncementRecord,
)
from golden_duckie.astock_data.presenters.announcements import render_announcement_evidence
from golden_duckie.astock_data.presenters.responses import AnnouncementEvidenceView
from golden_duckie.astock_data.stock.events import (
    enrich_announcements,
    get_announcements,
)
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError
from golden_duckie.core.markdown import parse_front_matter_fields
from golden_duckie.core.types import SecID
from golden_duckie.core.views import build_view
from golden_duckie.core.web_search import SearchHit, get_client, validate_query

_MAX_QUERY_CHARS = 128
_MAX_CANDIDATE_HITS = 5


def _company_name(secid: SecID) -> str | None:
    doc_path = stock_docs.find_doc(secid)
    if doc_path is None:
        return None
    try:
        text = doc_path.read_text(encoding="utf-8")
    except OSError:
        return None
    fields = parse_front_matter_fields(text)
    name = fields.get("name") or fields.get("shortname")
    if name is None or name == "":
        return None
    return str(name).strip().strip('"')


def _build_search_query(
    company: str | None,
    query: str,
    start_date: Date | None,
    end_date: Date | None,
) -> str:
    filters: list[str] = []
    if start_date is not None:
        filters.append(f"after:{start_date.isoformat()}")
    if end_date is not None:
        filters.append(f"before:{end_date.isoformat()}")
    filter_text = " ".join(filters)
    core = " ".join(part for part in (company, query) if part is not None and part != "").strip()
    if filter_text:
        available = max(_MAX_QUERY_CHARS - len(filter_text) - 1, 1)
        core = core[:available].strip()
        return f"{filter_text} {core}".strip()
    return core[:_MAX_QUERY_CHARS]


def _candidate_keywords(title: str | None, company: str | None) -> list[str]:
    if title is None or title == "":
        return []
    cleaned = re.sub(r"<[^>]+>", "", title)
    cleaned = re.split(r"\s+[_|]\s+", cleaned)[0].strip()
    cleaned = re.sub(r"^[^:：]{1,16}[:：]\s*", "", cleaned).strip()
    if not cleaned:
        return []
    position = cleaned.find("关于")
    base = cleaned[position:] if position >= 0 else cleaned
    if company is not None and company != "" and base.startswith(company):
        base = base[len(company) :].strip("：: ")
    candidates: list[str] = []

    def _add(value: str) -> None:
        value = value.strip(" _-|:：")
        if len(value) >= 4 and value not in candidates:
            candidates.append(value[:60])

    _add(base)
    short = re.sub(r"^关于", "", base)
    short = re.sub(r"(?:暨.*)?的?公告$", "", short).strip("：: ")
    _add(short)
    return candidates


def _hit_date_window(
    hit_date: Date | None,
    start_date: Date | None,
    end_date: Date | None,
) -> tuple[Date | None, Date | None]:
    if start_date is not None or end_date is not None:
        return start_date, end_date
    if hit_date is None:
        return None, None
    return hit_date - TimeDelta(days=2), hit_date + TimeDelta(days=2)


def _row_key(row: StockAnnouncementRecord) -> str:
    if row.announcement_id is not None and row.announcement_id != "":
        return row.announcement_id
    return f"{row.date}|{row.title}"


async def search_announcement_evidence(
    secid: SecID,
    query: str,
    *,
    start_date: Date | None = None,
    end_date: Date | None = None,
    metric_keyword: str | None = None,
    max_num_search_results: int = 8,
    max_num_results: int = 3,
    max_num_pdf_excerpt_chars: int = 600,
) -> AnnouncementEvidenceView:
    """Resolve announcement titles via web search, verify on CNINFO, parse PDF."""
    query = query.strip()
    if not query:
        raise InvalidInputError("query must not be blank.")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise InvalidInputError("start_date must be on or before end_date.")
    if not 1 <= max_num_search_results <= MAX_NUM_ANNOUNCEMENT_SEARCH_RESULTS:
        raise InvalidInputError(
            f"max_num_search_results must be between 1 and {MAX_NUM_ANNOUNCEMENT_SEARCH_RESULTS}."
        )
    if not 1 <= max_num_results <= MAX_NUM_ANNOUNCEMENT_RESULTS:
        raise InvalidInputError(
            f"max_num_results must be between 1 and {MAX_NUM_ANNOUNCEMENT_RESULTS}."
        )
    if not MIN_NUM_PDF_EXCERPT_CHARS <= max_num_pdf_excerpt_chars <= MAX_NUM_PDF_EXCERPT_CHARS:
        raise InvalidInputError(
            f"max_num_pdf_excerpt_chars must be between {MIN_NUM_PDF_EXCERPT_CHARS} "
            f"and {MAX_NUM_PDF_EXCERPT_CHARS}."
        )
    name = await asyncio.to_thread(_company_name, secid)
    search_query = _build_search_query(name, query, start_date, end_date)
    search_status = AnnouncementSearchStatus.DISABLED
    search_warning = ""
    web_hits: list[AnnouncementSearchHit] = []
    raw_hits: list[SearchHit] = []
    if max_num_search_results > 0 and search_query:
        try:
            response = await get_client().search(
                validate_query(search_query),
                max_num_search_results,
                need_content=False,
            )
        except GoldenDuckieError as exc:
            search_status = AnnouncementSearchStatus.FAILED
            search_warning = str(exc)[:300]
        else:
            raw_hits = list(response.hits)
            search_status = (
                AnnouncementSearchStatus.USED if raw_hits else AnnouncementSearchStatus.NO_HITS
            )
            web_hits = [
                AnnouncementSearchHit(
                    title=hit.title,
                    url=hit.url,
                    date=hit.date,
                    site_name=hit.site_name,
                    authority=hit.authority,
                    rerank_score=hit.rerank_score,
                    snippet=hit.snippet,
                )
                for hit in raw_hits
            ]

    tried_keywords: list[str] = []
    selected: list[StockAnnouncementRecord] = []
    seen: set[str] = set()

    async def collect_rows(
        keyword: str,
        window_start: Date | None,
        window_end: Date | None,
    ) -> list[StockAnnouncementRecord]:
        if not keyword or keyword in tried_keywords:
            return []
        tried_keywords.append(keyword)
        result = await get_announcements(
            secid,
            limit=max(max_num_results * 2, 5),
            start_date=window_start,
            end_date=window_end,
            keyword=keyword,
            parse_pdf=False,
        )
        return list(result.announcements)

    for hit in raw_hits[:_MAX_CANDIDATE_HITS]:
        if len(selected) >= max_num_results:
            break
        window_start, window_end = _hit_date_window(hit.date, start_date, end_date)
        for keyword in _candidate_keywords(hit.title, name):
            if len(selected) >= max_num_results:
                break
            rows = await collect_rows(keyword, window_start, window_end)
            for row in rows:
                key = _row_key(row)
                if key in seen:
                    continue
                seen.add(key)
                selected.append(row)
                if len(selected) >= max_num_results:
                    break
            if rows:
                break

    if not selected:
        rows = await collect_rows(query, start_date, end_date)
        for row in rows:
            key = _row_key(row)
            if key in seen:
                continue
            seen.add(key)
            selected.append(row)
            if len(selected) >= max_num_results:
                break

    selected = selected[:max_num_results]
    announcements = await enrich_announcements(
        secid,
        selected,
        keyword=metric_keyword,
        max_num_pdfs=max_num_results,
        max_num_chars=max_num_pdf_excerpt_chars,
    )
    result = AnnouncementEvidence(
        ok=True,
        secid=secid,
        name=name,
        query=query,
        metric_keyword=metric_keyword or "",
        start_date=start_date,
        end_date=end_date,
        search_query=search_query,
        search_status=search_status,
        search_warning=search_warning,
        web_hits=web_hits,
        tried_keywords=tried_keywords,
        announcements=announcements,
        num_announcements_returned=len(announcements),
        note=(
            "证据链：web 搜索仅用于定位公告标题/日期，最终公告与正文摘要来自巨潮 PDF；"
            "未命中可调整日期区间或检索词。"
        ),
    )
    return build_view(
        AnnouncementEvidenceView,
        result,
        markdown=render_announcement_evidence(result),
    )


__all__ = ["search_announcement_evidence"]
