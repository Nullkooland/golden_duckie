"""Provider module."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date as Date
from typing import Any

from golden_duckie.astock_data.dividend import classify_dividend_status
from golden_duckie.astock_data.limits import (
    MAX_NUM_DIVIDENDS,
    MAX_NUM_RESTRICTED_RELEASES,
    MAX_NUM_SHAREHOLDERS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    DividendHistory,
    DividendRecord,
    RestrictedReleaseRecord,
    RestrictedReleaseSchedule,
    ShareholderCountHistory,
    ShareholderCountRecord,
    StockEventKind,
    StockEvents,
)
from golden_duckie.core.errors import GoldenDuckieError, SourcePayloadError
from golden_duckie.core.format import format_money, format_shares
from golden_duckie.core.http import get_json
from golden_duckie.core.parse import (
    get_date_cn,
    parse_float,
    parse_int,
    parse_percent_ratio,
    parse_ratio,
    parse_rounded_float,
    parse_source_date,
    parse_str,
)
from golden_duckie.core.types import MarketType, SecID

from . import transport
from .common import (
    _EAST_MONEY_REFERER,
    _EMWEB_HOLDER_URL,
    _HEADERS,
    _HOLDER_COLUMNS,
    _REPORT_DIVIDEND,
    _REPORT_NUM_SHAREHOLDERS,
    _REPORT_RESTRICTED_RELEASE,
    _RESTRICTED_COLUMNS,
)

log = logging.getLogger(__name__)


async def _fetch_shareholder_count_history(
    secid: SecID, limit: int = 12
) -> ShareholderCountHistory:
    digits = secid.to_stock_code()
    limit = check_limit(limit, MAX_NUM_SHAREHOLDERS)
    rows = await transport._get_datacenter(
        _REPORT_NUM_SHAREHOLDERS,
        columns=_HOLDER_COLUMNS,
        filter_expr=f'(SECURITY_CODE="{digits}")',
        sort=("END_DATE", "-1"),
        limit=limit,
    )

    records: list[ShareholderCountRecord] = []
    for row in rows:
        average_market_cap = parse_float(row.get("AVG_MARKET_CAP"))
        total_cap = parse_float(row.get("TOTAL_MARKET_CAP"))
        records.append(
            ShareholderCountRecord(
                end_date=parse_source_date(row.get("END_DATE")),
                prev_end_date=parse_source_date(row.get("PRE_END_DATE")),
                num_shareholders=parse_int(row.get("HOLDER_NUM")),
                num_shareholders_prev=parse_int(row.get("PRE_HOLDER_NUM")),
                num_shareholders_changed=parse_int(row.get("HOLDER_NUM_CHANGE")),
                holder_change_ratio=parse_percent_ratio(row.get("HOLDER_NUM_RATIO")),
                price_change_ratio=parse_percent_ratio(row.get("INTERVAL_CHRATE")),
                avg_market_cap=average_market_cap,
                avg_market_cap_text=format_money(average_market_cap),
                avg_hold_shares=parse_rounded_float(row.get("AVG_HOLD_NUM")),
                total_market_cap=total_cap,
                total_market_cap_text=format_money(total_cap),
                total_a_shares=parse_int(row.get("TOTAL_A_SHARES")),
                notice_date=parse_source_date(row.get("HOLD_NOTICE_DATE")),
                share_change_reason=parse_str(row.get("CHANGE_REASON")),
            )
        )

    latest_end = records[0].end_date if records else None
    stale = latest_end is None or (get_date_cn() - latest_end).days > 270
    if stale:
        try:
            fallback = await fetch_shareholder_count_history_emweb(secid, limit)
        except GoldenDuckieError as exc:
            log.warning("EastMoney F10 holder-count fallback unavailable for %s: %s", secid, exc)
            fallback = None
        if fallback is not None and fallback.records:
            fallback_latest = fallback.records[0].end_date
            if latest_end is None or (fallback_latest is not None and fallback_latest > latest_end):
                if fallback.name is None and rows:
                    fallback = replace(fallback, name=parse_str(rows[0].get("SECURITY_NAME_ABBR")))
                return fallback

    return ShareholderCountHistory(
        ok=True,
        secid=secid,
        name=parse_str(rows[0].get("SECURITY_NAME_ABBR")) if rows else None,
        num_records=len(records),
        records=records,
        has_more=len(records) >= limit,
        note=("" if records else "EastMoney has no shareholder-count records for this code."),
    )


def _emweb_code(secid: SecID) -> str:
    prefix = "SH" if secid.market is MarketType.SH else "SZ"
    return f"{prefix}{secid.code}"


async def fetch_shareholder_count_history_emweb(
    secid: SecID, limit: int = 12
) -> ShareholderCountHistory:
    """Holder-count history from the EastMoney F10 shareholder-research page.

    Used as a fallback when the datacenter ``RPT_HOLDERNUM_DET`` series ends at
    an old period: the F10 page carries the latest periodic disclosures even
    for companies whose datacenter rows are stale.
    """
    limit = check_limit(limit, MAX_NUM_SHAREHOLDERS)
    body = await get_json(
        _EMWEB_HOLDER_URL,
        params={"code": _emweb_code(secid)},
        headers={**_HEADERS, "Referer": _EAST_MONEY_REFERER},
    )
    raw_rows = body.get("gdrs")
    if not isinstance(raw_rows, list):
        raise SourcePayloadError(f"EastMoney F10 returned no holder-count rows for {secid}.")
    parsed: list[tuple[Date, int, dict[str, Any]]] = []
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        end_date = parse_source_date(row.get("END_DATE"))
        num_shareholders = parse_int(row.get("HOLDER_TOTAL_NUM"))
        if end_date is None or num_shareholders is None:
            continue
        parsed.append((end_date, num_shareholders, row))
    parsed.sort(key=lambda item: item[0], reverse=True)
    parsed = parsed[:limit]
    records: list[ShareholderCountRecord] = []
    for index, (end_date, num_shareholders, row) in enumerate(parsed):
        prev_end_date: Date | None = None
        num_shareholders_prev: int | None = None
        if index + 1 < len(parsed):
            prev_end_date, num_shareholders_prev, _ = parsed[index + 1]
        num_shareholders_changed = (
            num_shareholders - num_shareholders_prev if num_shareholders_prev is not None else None
        )
        holder_change_ratio = parse_percent_ratio(row.get("TOTAL_NUM_RATIO"))
        avg_hold_shares = parse_float(row.get("AVG_FREE_SHARES"))
        avg_market_cap = parse_float(row.get("AVG_HOLD_AMT"))
        records.append(
            ShareholderCountRecord(
                end_date=end_date,
                prev_end_date=prev_end_date,
                num_shareholders=num_shareholders,
                num_shareholders_prev=num_shareholders_prev,
                num_shareholders_changed=num_shareholders_changed,
                holder_change_ratio=holder_change_ratio,
                price_change_ratio=None,
                avg_market_cap=avg_market_cap,
                avg_market_cap_text=format_money(avg_market_cap),
                avg_hold_shares=avg_hold_shares,
                total_market_cap=None,
                total_market_cap_text="",
                total_a_shares=None,
                notice_date=None,
                share_change_reason=parse_str(row.get("HOLD_FOCUS")),
            )
        )
    return ShareholderCountHistory(
        ok=True,
        secid=secid,
        name=None,
        num_records=len(records),
        records=records,
        has_more=len(raw_rows) > len(records),
        note="来源：东财 F10 股东研究（datacenter 披露日期偏旧时回退）。",
    )


async def fetch_dividend_history(secid: SecID, limit: int = 20) -> DividendHistory:
    digits = secid.to_stock_code()
    limit = check_limit(limit, MAX_NUM_DIVIDENDS)
    rows = await transport._get_datacenter(
        _REPORT_DIVIDEND,
        filter_expr=f'(SECURITY_CODE="{digits}")',
        sort=("REPORT_DATE", "-1"),
        limit=limit,
    )

    records: list[DividendRecord] = []
    for row in rows:
        progress = parse_str(row.get("ASSIGN_PROGRESS"))
        ex_date = parse_source_date(row.get("EX_DIVIDEND_DATE"))
        status = classify_dividend_status(progress, ex_date)
        records.append(
            DividendRecord(
                report_date=parse_source_date(row.get("REPORT_DATE")),
                progress=progress,
                plan=parse_str(row.get("IMPL_PLAN_PROFILE")),
                cash_dividend_per_10=parse_rounded_float(row.get("PRETAX_BONUS_RMB"), 4),
                dividend_yield=parse_ratio(row.get("DIVIDENT_RATIO")),
                bonus_per_10=parse_rounded_float(row.get("BONUS_RATIO"), 4),
                transfer_per_10=parse_rounded_float(row.get("IT_RATIO"), 4),
                record_date=parse_source_date(row.get("EQUITY_RECORD_DATE")),
                ex_dividend_date=ex_date,
                notice_date=parse_source_date(row.get("NOTICE_DATE")),
                eps=parse_rounded_float(row.get("BASIC_EPS"), 4),
                bps=parse_rounded_float(row.get("BVPS"), 4),
                net_profit_yoy=parse_percent_ratio(row.get("PNP_YOY_RATIO")),
                status=status,
            )
        )

    return DividendHistory(
        ok=True,
        secid=secid,
        name=parse_str(rows[0].get("SECURITY_NAME_ABBR")) if rows else None,
        num_records=len(records),
        records=records,
        has_more=len(records) >= limit,
    )


async def _fetch_restricted_release(secid: SecID, limit: int = 10) -> RestrictedReleaseSchedule:
    digits = secid.to_stock_code()
    limit = check_limit(limit, MAX_NUM_RESTRICTED_RELEASES)
    rows = await transport._get_datacenter(
        _REPORT_RESTRICTED_RELEASE,
        columns=_RESTRICTED_COLUMNS,
        filter_expr=f'(SECURITY_CODE="{digits}")',
        sort=("FREE_DATE", "-1"),
        limit=limit,
    )

    records: list[RestrictedReleaseRecord] = []
    for row in rows:
        shares = parse_float(row.get("CURRENT_FREE_SHARES"))
        shares = shares * 1e4 if shares is not None else None
        cap = parse_float(row.get("LIFT_MARKET_CAP"))
        cap = cap * 1e4 if cap is not None else None
        records.append(
            RestrictedReleaseRecord(
                free_date=parse_source_date(row.get("FREE_DATE")),
                free_shares=parse_int(shares),
                free_shares_text=format_shares(shares),
                lift_market_cap=cap,
                lift_market_cap_text=format_money(cap),
                share_type=parse_str(row.get("FREE_SHARES_TYPE")),
                num_shareholders=parse_int(row.get("BATCH_HOLDER_NUM")),
                float_ratio=parse_ratio(row.get("FREE_RATIO"), 6),
                total_ratio=parse_ratio(row.get("TOTAL_RATIO"), 6),
                return_before_20d=parse_percent_ratio(row.get("B20_ADJCHRATE")),
                return_after_20d=parse_percent_ratio(row.get("A20_ADJCHRATE")),
            )
        )

    return RestrictedReleaseSchedule(
        ok=True,
        secid=secid,
        name=parse_str(rows[0].get("SECURITY_NAME_ABBR")) if rows else None,
        num_records=len(records),
        records=records,
        has_more=len(records) >= limit,
    )


async def fetch_stock_events(
    secid: SecID,
    kind: StockEventKind = StockEventKind.DIVIDEND,
    limit: int = 20,
) -> StockEvents:
    """Unified event/disclosure tool: holder count, dividend or unlock schedule."""
    kind = StockEventKind(kind)
    if kind is StockEventKind.NUM_SHAREHOLDERS:
        holder_res = await _fetch_shareholder_count_history(secid, limit)
        return StockEvents(
            ok=True,
            secid=holder_res.secid,
            name=holder_res.name,
            kind=kind,
            num_events=holder_res.num_records,
            events=holder_res.records,
            has_more=holder_res.has_more,
            note=holder_res.note,
        )
    if kind is StockEventKind.DIVIDEND:
        dividend_res = await fetch_dividend_history(secid, limit)
        return StockEvents(
            ok=True,
            secid=dividend_res.secid,
            name=dividend_res.name,
            kind=kind,
            num_events=dividend_res.num_records,
            events=dividend_res.records,
            has_more=dividend_res.has_more,
        )
    release_res = await _fetch_restricted_release(secid, limit)
    return StockEvents(
        ok=True,
        secid=release_res.secid,
        name=release_res.name,
        kind=kind,
        num_events=release_res.num_records,
        events=release_res.records,
        has_more=release_res.has_more,
    )
