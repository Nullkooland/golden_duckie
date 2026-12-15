"""Provider module."""

from __future__ import annotations

from datetime import timedelta as TimeDelta
from typing import Any

from golden_duckie.astock_data.limits import (
    MAX_NUM_RESEARCH_REPORTS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    ForecastYear,
    ResearchForecast,
    ResearchReport,
    ResearchReportRecord,
)
from golden_duckie.core.errors import (
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.parse import (
    get_date_cn,
    parse_int,
    parse_rounded_float,
    parse_source_date,
    parse_str,
)
from golden_duckie.core.types import SecID

from . import transport
from .common import _PDF_URL_TEMPLATE, _REPORT_API_HOST, _REPORT_LIST_PATH


async def fetch_research_reports(
    secid: SecID,
    limit: int = 20,
    days: int = 0,
) -> ResearchReport:
    digits = secid.to_stock_code()
    limit = check_limit(limit, MAX_NUM_RESEARCH_REPORTS)
    if not 0 <= days <= 3650:
        raise InvalidInputError("days must be between 0 and 3650.")

    today = get_date_cn()
    page_size = min(limit, 100)
    base_params = {
        "industryCode": "*",
        "pageSize": str(page_size),
        "industry": "*",
        "rating": "*",
        "ratingChange": "*",
        "beginTime": (today - TimeDelta(days=days)).isoformat() if days else "2000-01-01",
        "endTime": today.isoformat(),
        "fields": "",
        "qType": "0",
        "orgCode": "",
        "code": digits,
        "rcode": "",
    }
    reports: list[ResearchReportRecord] = []
    hits: int | None = None
    current_year: int | None = None
    stock_name: str | None = None
    page_no = 1
    while len(reports) < limit:
        params = {
            **base_params,
            "pageNo": str(page_no),
            "p": str(page_no),
            "pageNum": str(page_no),
            "pageNumber": str(page_no),
        }
        body = await transport._get_json(f"{_REPORT_API_HOST}/{_REPORT_LIST_PATH}", params)
        items = body.get("data")
        if not isinstance(items, list):
            if page_no == 1:
                raise SourcePayloadError(
                    f"no research reports returned for {secid!r}; the code may have no "
                    "coverage or the endpoint returned an unexpected payload."
                )
            break
        if not items:
            break
        if hits is None:
            hits = parse_int(body.get("hits"))
        if current_year is None:
            current_year = parse_int(body.get("currentYear")) or today.year
        if stock_name is None:
            stock_name = parse_str(items[0].get("stockName"))
        for item in items:
            if len(reports) >= limit:
                break
            if not isinstance(item, dict):
                continue
            report_info_code = parse_str(item.get("infoCode"))
            reports.append(
                ResearchReportRecord(
                    date=parse_source_date(item.get("publishDate")),
                    title=parse_str(item.get("title")),
                    org=parse_str(item.get("orgSName") or item.get("orgName")),
                    rating=parse_str(item.get("emRatingName")),
                    previous_rating=parse_str(item.get("lastEmRatingName")),
                    rating_change=_get_rating_change(item),
                    rating_change_code=parse_int(item.get("ratingChange")),
                    researcher=parse_str(item.get("researcher")),
                    industry=parse_str(item.get("indvInduName")),
                    forecast=ResearchForecast(
                        this_year=ForecastYear(
                            year=current_year,
                            eps=parse_rounded_float(item.get("predictThisYearEps"), 3),
                            pe=parse_rounded_float(item.get("predictThisYearPe")),
                        ),
                        next_year=ForecastYear(
                            year=current_year + 1,
                            eps=parse_rounded_float(item.get("predictNextYearEps"), 3),
                            pe=parse_rounded_float(item.get("predictNextYearPe")),
                        ),
                        year_after=ForecastYear(
                            year=current_year + 2,
                            eps=parse_rounded_float(item.get("predictNextTwoYearEps"), 3),
                            pe=parse_rounded_float(item.get("predictNextTwoYearPe")),
                        ),
                    ),
                    pdf_url=(
                        _PDF_URL_TEMPLATE.format(info_code=report_info_code)
                        if report_info_code is not None and report_info_code != ""
                        else None
                    ),
                    report_info_code=report_info_code,
                )
            )
        if hits is not None and len(reports) >= hits:
            break
        if len(items) < page_size:
            break
        page_no += 1
    if page_no == 1 and not reports:
        raise SourcePayloadError(f"no research reports returned for {secid!r}.")
    return ResearchReport(
        ok=True,
        secid=secid,
        name=stock_name,
        num_days=None if days == 0 else days,
        num_reports_all=hits,
        num_reports=len(reports),
        reports=reports,
        has_more=hits is not None and hits > len(reports),
    )


def _get_rating_change(item: dict[str, Any]) -> str | None:
    current = str(item.get("emRatingName") or "").strip()
    previous = str(item.get("lastEmRatingName") or "").strip()
    if not current:
        return None
    if not previous:
        return "首次覆盖"
    if current == previous:
        return "维持"
    return "调整"
