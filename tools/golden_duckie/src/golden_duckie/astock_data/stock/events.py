"""Per-stock corporate-event aggregation: event storage TTL + source fallback."""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import date as Date

from golden_duckie.astock_data.dividend import classify_dividend_status
from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.limits import (
    MAX_NUM_ANNOUNCEMENTS,
    MAX_NUM_PDF_EXCERPT_CHARS,
    MAX_NUM_PDFS,
    MIN_NUM_PDF_EXCERPT_CHARS,
    SNAPSHOT_CACHE_TTL_SECONDS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    AnnouncementPdf,
    AnnouncementPdfStatus,
    DividendRecord,
    StockAnnouncementRecord,
    StockAnnouncements,
    StockEventKind,
    StockEvents,
)
from golden_duckie.astock_data.sources import cninfo, east_money, ths
from golden_duckie.astock_data.storage.stock import announcements as announcement_storage
from golden_duckie.astock_data.storage.stock import events as event_storage
from golden_duckie.astock_data.storage.stock.models import StockDataset
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.pdf import extract_excerpt
from golden_duckie.core.types import SecID

log = logging.getLogger(__name__)


async def get_events(
    secid: SecID,
    kind: StockEventKind = StockEventKind.DIVIDEND,
    limit: int = 20,
    *,
    force_refresh: bool = False,
) -> StockEvents:
    """Get event history from fresh per-stock storage or EastMoney."""
    kind = StockEventKind(kind)
    dataset = StockDataset(kind.value)
    ttl_seconds = SNAPSHOT_CACHE_TTL_SECONDS
    if ttl_seconds > 0 and not force_refresh:
        entries = await asyncio.to_thread(event_storage.list_events, secid)
        entry = next((item for item in entries if item.dataset is dataset), None)
        if entry is not None:
            age = (get_now_cn() - entry.updated_at).total_seconds()
            if age <= ttl_seconds:
                stored = await asyncio.to_thread(event_storage.load_events, secid, dataset)
                if kind is StockEventKind.DIVIDEND:
                    stored = [
                        replace(
                            row,
                            status=classify_dividend_status(row.progress, row.ex_dividend_date),
                        )
                        if isinstance(row, DividendRecord) and row.status is None
                        else row
                        for row in stored
                    ]
                if len(stored) >= limit:
                    shown = stored[:limit]
                    return StockEvents(
                        ok=True,
                        secid=secid,
                        name=entry.name,
                        kind=kind,
                        num_events=len(shown),
                        events=shown,
                        has_more=len(stored) > len(shown),
                    )

    async def fetch_east_money() -> tuple[StockEvents, str]:
        events = await east_money.fetch_stock_events(secid, kind, limit)
        return events, east_money.SOURCE_KEY

    async def fetch_ths() -> tuple[StockEvents, str]:
        dividend_history = await ths.fetch_dividend_history(secid, limit)
        events = StockEvents(
            ok=True,
            secid=dividend_history.secid,
            name=dividend_history.name,
            kind=kind,
            num_events=dividend_history.num_records,
            events=dividend_history.records,
            has_more=dividend_history.has_more,
        )
        return events, ths.SOURCE_KEY

    sources = [FallbackSource(east_money.SOURCE_KEY, fetch_east_money, primary=True)]
    if kind is StockEventKind.DIVIDEND:
        sources.append(FallbackSource(ths.SOURCE_KEY, fetch_ths))
    result, source_key = await run_fallback(
        sources,
        context=f"stock events {secid} ({kind.value})",
        build_error=lambda detail: (
            f"stock events unavailable for {secid!r} ({kind.value}): {detail}."
        ),
    )
    if ttl_seconds > 0:
        await asyncio.to_thread(
            event_storage.store_events,
            secid,
            dataset,
            list(result.events),
            name=result.name,
            source=source_key,
        )
    return result


async def enrich_announcements(
    secid: SecID,
    announcements: Sequence[StockAnnouncementRecord],
    *,
    keyword: str | None = None,
    max_num_pdfs: int = 3,
    max_num_chars: int = 600,
) -> list[StockAnnouncementRecord]:
    """Download/cache PDFs (or reuse cached files) and attach text excerpts."""
    enriched = list(announcements)
    if not enriched or max_num_pdfs <= 0:
        return enriched
    semaphore = asyncio.Semaphore(4)

    async def enrich_one(
        index: int, row: StockAnnouncementRecord
    ) -> tuple[int, StockAnnouncementRecord]:
        if row.date is None:
            return index, row
        title = row.title or row.announcement_id or "announcement"
        path = announcement_storage.announcement_pdf_path(secid, row.date, title)
        async with semaphore:
            try:
                if not path.exists():
                    if row.pdf_url is None or row.pdf_url == "":
                        return index, row
                    content = await cninfo.fetch_announcement_pdf(row.pdf_url)
                    path = await asyncio.to_thread(
                        announcement_storage.store_announcement_pdf,
                        secid,
                        row.date,
                        title,
                        content,
                    )
                excerpt = await asyncio.to_thread(
                    extract_excerpt,
                    path,
                    keyword=keyword,
                    max_num_chars=max_num_chars,
                )
            except (GoldenDuckieError, OSError) as exc:
                log.warning(
                    "announcement PDF unavailable for %s (%s): %s",
                    secid,
                    row.title,
                    exc,
                )
                existing_path = row.pdf.path if row.pdf is not None else None
                return index, replace(
                    row,
                    pdf=AnnouncementPdf(
                        status=AnnouncementPdfStatus.ERROR,
                        path=path if path.exists() else existing_path,
                        error=f"{type(exc).__name__}: {exc}"[:200],
                    ),
                )
        return index, replace(
            row,
            pdf=AnnouncementPdf(
                status=AnnouncementPdfStatus.OK,
                path=path,
                num_pages=excerpt.num_pages,
                excerpt=excerpt.excerpt,
            ),
        )

    results = await asyncio.gather(
        *(enrich_one(index, row) for index, row in enumerate(enriched[:max_num_pdfs]))
    )
    for index, row in results:
        enriched[index] = row
    return enriched


async def _enrich_announcements_with_pdfs(
    secid: SecID,
    result: StockAnnouncements,
    *,
    keyword: str | None,
    max_num_pdfs: int,
    max_num_chars: int,
) -> StockAnnouncements:
    if not result.announcements or max_num_pdfs <= 0:
        return result
    original_rows = list(result.announcements)
    announcements = await enrich_announcements(
        secid,
        original_rows,
        keyword=keyword,
        max_num_pdfs=max_num_pdfs,
        max_num_chars=max_num_chars,
    )
    target = announcements[:max_num_pdfs]
    parsed = sum(
        1 for row in target if row.pdf is not None and row.pdf.status is AnnouncementPdfStatus.OK
    )
    failed = sum(
        1 for row in target if row.pdf is not None and row.pdf.status is AnnouncementPdfStatus.ERROR
    )
    summary = f"PDF 解析：成功 {parsed} 条（最多解析 {max_num_pdfs} 条）"
    if failed:
        summary += f"，失败 {failed} 条"
    base_note = result.note or ""
    return replace(
        result,
        announcements=announcements,
        note=f"{base_note} {summary}。".strip(),
    )


async def get_announcements(
    secid: SecID,
    *,
    limit: int = 20,
    start_date: Date | None = None,
    end_date: Date | None = None,
    keyword: str | None = None,
    category: str | None = None,
    parse_pdf: bool = True,
    pdf_keyword: str | None = None,
    max_num_pdfs: int = 3,
    max_num_pdf_excerpt_chars: int = 600,
) -> StockAnnouncements:
    """Announcement search plus optional cached PDF download and text excerpt."""
    limit = check_limit(limit, MAX_NUM_ANNOUNCEMENTS)
    check_limit(max_num_pdfs, MAX_NUM_PDFS, "max_num_pdfs")
    if not MIN_NUM_PDF_EXCERPT_CHARS <= max_num_pdf_excerpt_chars <= MAX_NUM_PDF_EXCERPT_CHARS:
        raise InvalidInputError(
            f"max_num_pdf_excerpt_chars must be between {MIN_NUM_PDF_EXCERPT_CHARS} "
            f"and {MAX_NUM_PDF_EXCERPT_CHARS}."
        )
    if start_date is not None and end_date is not None and start_date > end_date:
        raise InvalidInputError("start_date must be on or before end_date.")
    filtered = any(value is not None for value in (start_date, end_date, keyword, category))
    ttl = SNAPSHOT_CACHE_TTL_SECONDS
    result: StockAnnouncements | None = None
    if not filtered:
        meta, stored = await asyncio.gather(
            asyncio.to_thread(announcement_storage.load_meta, secid),
            asyncio.to_thread(announcement_storage.load_announcements, secid),
        )
        if (
            stored
            and meta is not None
            and meta.updated_at is not None
            and (get_now_cn() - meta.updated_at).total_seconds() <= ttl
            and len(stored) >= limit
        ):
            total_raw = meta.extra.get("num_announcements_total")
            total = int(total_raw) if isinstance(total_raw, (int, float)) else len(stored)
            shown = stored[:limit]
            result = StockAnnouncements(
                ok=True,
                secid=secid,
                name=meta.name,
                source=cninfo.SOURCE_NAME,
                num_announcements_returned=len(shown),
                num_announcements_total=total,
                announcements=shown,
                has_more=total > len(shown) or len(stored) > len(shown),
                note="公告检索（本地 storage）。",
            )
    if result is None:
        result = await cninfo.fetch_announcements(
            secid,
            limit=limit,
            start_date=start_date,
            end_date=end_date,
            keyword=keyword,
            category=category,
        )
        if not filtered and ttl > 0 and result.announcements:
            await asyncio.to_thread(
                announcement_storage.store_announcements,
                secid,
                result.announcements,
                name=result.name,
                source=cninfo.SOURCE_NAME,
                num_announcements_total=result.num_announcements_total,
            )
    if parse_pdf:
        result = await _enrich_announcements_with_pdfs(
            secid,
            result,
            keyword=pdf_keyword if pdf_keyword is not None else keyword,
            max_num_pdfs=max_num_pdfs,
            max_num_chars=max_num_pdf_excerpt_chars,
        )
    return result


__all__ = ["enrich_announcements", "get_announcements", "get_events"]
