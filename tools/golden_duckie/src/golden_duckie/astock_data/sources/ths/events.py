"""Tonghuashun F10 dividend history adapter."""

from __future__ import annotations

import re
from datetime import date as Date

from golden_duckie.astock_data.limits import MAX_NUM_DIVIDENDS, check_limit
from golden_duckie.astock_data.models import (
    DividendHistory,
    DividendRecord,
)
from golden_duckie.core.errors import (
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import (
    parse_percent_ratio,
    parse_rounded_float,
    parse_source_date,
)
from golden_duckie.core.types import SecID

from .common import (
    _THS_F10_BASE_URL,
    THS_F10_REFERER,
    _is_a_share_stock,
)
from .html import (
    _cell,
    _clean_text,
    _header_index,
    _html_name,
    _parse_html_tables,
)


def _parse_report_period(value: object) -> Date | None:
    text = _clean_text(value)
    if text is None:
        return None
    parsed = parse_source_date(text)
    if parsed is not None:
        return parsed
    match = re.fullmatch(r"(\d{4})\s*(一季报|中报|三季报|年报)", text)
    if match is None:
        return None
    month_day = {"一季报": (3, 31), "中报": (6, 30), "三季报": (9, 30), "年报": (12, 31)}
    month, day = month_day[match.group(2)]
    try:
        return Date(int(match.group(1)), month, day)
    except ValueError:
        return None


def _parse_plan_amount(plan: str | None, keyword: str) -> float | None:
    if plan is None:
        return None
    match = re.search(rf"(?:10\s*)?{keyword}\s*([0-9]+(?:\.[0-9]+)?)", plan)
    if match is None:
        return None
    return parse_rounded_float(match.group(1), 4)


def _parse_dividend_yield(value: object) -> float | None:
    text = _clean_text(value)
    if text is None:
        return None
    return parse_percent_ratio(text.rstrip("%").strip(), 6)


async def fetch_dividend_history(secid: SecID, limit: int = 20) -> DividendHistory:
    """Fetch Tonghuashun F10 dividend history."""
    if not _is_a_share_stock(secid):
        raise InvalidInputError("Tonghuashun dividend history supports A-share stocks only.")
    limit = check_limit(limit, MAX_NUM_DIVIDENDS)
    url = f"{_THS_F10_BASE_URL}/{secid.code}/bonus.html"
    text = await get_text(url, referer=THS_F10_REFERER, encoding="gbk")
    table = next(
        (
            table
            for table in _parse_html_tables(text)
            if _header_index(table.headers, ("报告期",)) is not None
            and _header_index(table.headers, ("分红方案说明",)) is not None
        ),
        None,
    )
    if table is None:
        raise SourcePayloadError(f"no Tonghuashun dividend table for {secid}.")
    headers = table.headers
    period_idx = _header_index(headers, ("报告期",))
    board_idx = _header_index(headers, ("董事会日期",))
    shareholder_idx = _header_index(headers, ("股东大会预案公告日期",))
    notice_idx = _header_index(headers, ("实施公告日",))
    plan_idx = _header_index(headers, ("分红方案说明",))
    record_idx = _header_index(headers, ("股权登记日",))
    ex_idx = _header_index(headers, ("除权除息日",))
    progress_idx = _header_index(headers, ("方案进度",))
    yield_idx = _header_index(headers, ("税前分红率", "股息率"))
    all_rows = [row for row in table.rows if _clean_text(_cell(row, period_idx)) is not None]
    records: list[DividendRecord] = []
    for row in all_rows[:limit]:
        plan = _clean_text(_cell(row, plan_idx))
        notice_date = (
            parse_source_date(_cell(row, notice_idx))
            or parse_source_date(_cell(row, shareholder_idx))
            or parse_source_date(_cell(row, board_idx))
        )
        records.append(
            DividendRecord(
                report_date=_parse_report_period(_cell(row, period_idx)),
                progress=_clean_text(_cell(row, progress_idx)),
                plan=plan,
                cash_dividend_per_10=_parse_plan_amount(plan, "派"),
                dividend_yield=_parse_dividend_yield(_cell(row, yield_idx)),
                bonus_per_10=_parse_plan_amount(plan, "送"),
                transfer_per_10=_parse_plan_amount(plan, "转(?:增)?"),
                record_date=parse_source_date(_cell(row, record_idx)),
                ex_dividend_date=parse_source_date(_cell(row, ex_idx)),
                notice_date=notice_date,
                eps=None,
                bps=None,
                net_profit_yoy=None,
            )
        )
    return DividendHistory(
        ok=True,
        secid=secid,
        name=_html_name(text),
        num_records=len(records),
        records=records,
        has_more=len(all_rows) > limit,
    )


__all__ = ["fetch_dividend_history"]
