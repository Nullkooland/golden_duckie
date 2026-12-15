"""Provider module."""

from __future__ import annotations

import logging
import re
from functools import partial
from typing import Any

from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.limits import (
    MAX_NUM_BOARD_STOCKS,
    MAX_NUM_LIMIT_UP_STOCKS,
    check_limit,
)
from golden_duckie.astock_data.models import (
    BoardStockRecord,
    BoardStocks,
    IndexConstituentRecord,
    IndexConstituents,
    LimitUpPool,
    LimitUpStockRecord,
    StockCode,
)
from golden_duckie.core.errors import (
    GoldenDuckieError,
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.format import format_money
from golden_duckie.core.parse import (
    get_date_cn,
    parse_clock,
    parse_compact_source_date,
    parse_float,
    parse_int,
    parse_percent_ratio,
    parse_rounded_float,
    parse_source_date,
    parse_str,
)
from golden_duckie.core.types import MarketType, SecID

from . import transport
from .common import (
    _BOARD_FS_TEMPLATE,
    _BOARD_STOCK_FIELDS,
    _CLIST_SORT_FIELD_CHANGE,
    _CLIST_SORT_FIELD_DEFAULT,
    _CLIST_UT,
    _DATACENTER_HOST,
    _DATACENTER_PATH,
    _PUSH2EX_HOST,
    _QUOTE_CLIST_PATH,
    _QUOTE_DELAY_HOST,
    _QUOTE_HOST,
    _QUOTE_STOCK_PATH,
    _REPORT_INDEX_CONSTITUENT,
    _ZT_POOL_DPT,
    _ZT_POOL_PATH,
    _ZT_POOL_UT,
    SOURCE_KEY,
)

log = logging.getLogger(__name__)


async def _get_clist(
    filter_expression: str,
    fields: str,
    limit: int,
    *,
    sort_field: str = _CLIST_SORT_FIELD_DEFAULT,
    ut: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch rows from the push2 quote list endpoint (100 rows per page max)."""
    rows: list[dict[str, Any]] = []
    page_size = min(limit, 100)
    page = 1
    hosts = [_QUOTE_HOST]
    if _QUOTE_DELAY_HOST not in hosts:
        hosts.append(_QUOTE_DELAY_HOST)
    while len(rows) < limit:
        params = {
            "pn": str(page),
            "pz": str(page_size),
            "po": "1",
            "np": "1",
            "fltt": "2",
            "invt": "2",
            "fid": sort_field,
            "fs": filter_expression,
            "fields": fields,
        }
        if ut is not None and ut != "":
            params["ut"] = ut

        async def fetch_host(host: str, query_params: dict[str, str]) -> dict[str, Any]:
            return await transport._get_json(f"{host}/{_QUOTE_CLIST_PATH}", query_params)

        body = await run_fallback(
            [
                FallbackSource(host, partial(fetch_host, host, params), primary=index == 0)
                for index, host in enumerate(hosts)
            ],
            context=f"EastMoney quote list page {page}",
            build_error=lambda detail: f"EastMoney quote list unavailable: {detail}.",
        )
        data = body.get("data")
        ranking_rows = data.get("diff") if isinstance(data, dict) else None
        if not isinstance(ranking_rows, list) or not ranking_rows:
            break
        rows.extend(item for item in ranking_rows if isinstance(item, dict))
        if len(ranking_rows) < page_size:
            break
        page += 1
    return rows[:limit]


async def fetch_board_stocks(board: SecID, limit: int = 50) -> BoardStocks:
    limit = check_limit(limit, MAX_NUM_BOARD_STOCKS)
    match = re.fullmatch(r"BK\d{4}", board.code.upper())
    if board.market is not MarketType.BOARD or match is None:
        raise InvalidInputError(
            "board must be a board secid such as 90.BK0478; "
            "use search_instrument to translate a board name first."
        )
    board_id = SecID(MarketType.BOARD, match.group(0))
    board_code = board_id.code

    rows = await _get_clist(
        _BOARD_FS_TEMPLATE.format(code=board_code),
        _BOARD_STOCK_FIELDS,
        limit,
        sort_field=_CLIST_SORT_FIELD_CHANGE,
        ut=_CLIST_UT,
    )
    if not rows:
        raise SourcePayloadError(f"no constituent data for board {board_code}.")

    stocks: list[BoardStockRecord] = []
    for item in rows:
        amount = parse_float(item.get("f6"))
        main_net = parse_float(item.get("f62"))
        total_cap = parse_float(item.get("f20"))
        float_cap = parse_float(item.get("f21"))
        stock_code_text = parse_str(item.get("f12"))
        stocks.append(
            BoardStockRecord(
                stock_code=(StockCode(stock_code_text) if stock_code_text is not None else None),
                name=parse_str(item.get("f14")),
                price=parse_rounded_float(item.get("f2")),
                change_ratio=parse_percent_ratio(item.get("f3")),
                volume_lots=parse_int(item.get("f5")),
                amount=amount,
                amount_text=format_money(amount),
                turnover_rate=parse_percent_ratio(item.get("f8")),
                pe=parse_rounded_float(item.get("f9")),
                pb=parse_rounded_float(item.get("f23")),
                total_market_cap=total_cap,
                total_market_cap_text=format_money(total_cap),
                float_market_cap=float_cap,
                float_market_cap_text=format_money(float_cap),
                main_net_inflow=main_net,
                main_net_inflow_text=format_money(main_net),
            )
        )

    board_name: str | None = None
    try:
        meta = await transport._get_json(
            f"{_QUOTE_HOST}/{_QUOTE_STOCK_PATH}",
            {
                "secid": str(board_id),
                "fltt": "2",
                "invt": "2",
                "fields": "f57,f58",
            },
        )
        data = meta.get("data")
        if isinstance(data, dict):
            board_name = parse_str(data.get("f58"))
    except GoldenDuckieError as exc:
        log.warning("EastMoney board metadata unavailable for %s: %s", board_id, exc)
        board_name = None

    return BoardStocks(
        ok=True,
        secid=board_id,
        num_stocks=len(stocks),
        stocks=stocks,
        board_name=board_name,
        has_more=len(stocks) >= limit,
    )


async def fetch_limit_up_pool(limit: int = 100) -> LimitUpPool:
    limit = check_limit(limit, MAX_NUM_LIMIT_UP_STOCKS)
    today = get_date_cn()

    body = await transport._get_json(
        f"{_PUSH2EX_HOST}/{_ZT_POOL_PATH}",
        {
            "ut": _ZT_POOL_UT,
            "dpt": _ZT_POOL_DPT,
            "Pageindex": "0",
            "pagesize": str(limit),
            "sort": "fbt:asc",
            "date": today.strftime("%Y%m%d"),
        },
    )
    data = body.get("data")
    if not isinstance(data, dict):
        return LimitUpPool(
            ok=True,
            date=today,
            num_stocks=0,
            stocks=[],
            note="no limit-up pool yet (non-trading day, before the open, or not published).",
        )

    rows: list[LimitUpStockRecord] = []
    for item in data.get("pool") or []:
        if not isinstance(item, dict):
            continue
        price = parse_float(item.get("p"))
        price = price / 1000 if price is not None else None
        stat = item.get("zttj") if isinstance(item.get("zttj"), dict) else {}
        fund = parse_float(item.get("fund"))
        amount = parse_float(item.get("amount"))
        float_cap = parse_float(item.get("ltsz"))
        stock_code_text = parse_str(item.get("c"))
        rows.append(
            LimitUpStockRecord(
                stock_code=(StockCode(stock_code_text) if stock_code_text is not None else None),
                name=parse_str(item.get("n")),
                price=parse_rounded_float(price),
                change_ratio=parse_percent_ratio(item.get("zdp")),
                amount=amount,
                amount_text=format_money(amount),
                turnover_rate=parse_percent_ratio(item.get("hs")),
                num_consecutive_boards=parse_int(item.get("lbc")),
                first_seal_time=parse_clock(item.get("fbt")),
                last_seal_time=parse_clock(item.get("lbt")),
                seal_amount=fund,
                seal_amount_text=format_money(fund),
                num_opens=parse_int(item.get("zbc")),
                float_market_cap=float_cap,
                float_market_cap_text=format_money(float_cap),
                industry=parse_str(item.get("hybk")),
                num_limit_up_days=parse_int(stat.get("days")),
                num_limit_ups=parse_int(stat.get("ct")),
            )
        )

    return LimitUpPool(
        ok=True,
        date=parse_compact_source_date(data.get("qdate")) or today,
        num_stocks=len(rows),
        stocks=rows,
        has_more=len(rows) >= limit,
    )


async def fetch_index_constituents(
    index_code: str = "000300", *, max_num_pages: int = 100
) -> IndexConstituents:
    """Fetch all constituents of one EastMoney index code (e.g. 000300)."""
    code = index_code.strip().upper()
    if code.endswith((".SH", ".SZ")):
        code = code[:6]
    if re.fullmatch(r"\d{6}", code) is None:
        raise InvalidInputError(f"invalid index code: {index_code!r}")
    rows: list[dict[str, Any]] = []
    total = 0
    index_name: str | None = None
    for page in range(1, max_num_pages + 1):
        body = await transport._get_json(
            f"{_DATACENTER_HOST}/{_DATACENTER_PATH}",
            {
                "reportName": _REPORT_INDEX_CONSTITUENT,
                "columns": "ALL",
                "source": "WEB",
                "client": "WEB",
                "filter": f'(INDEX_CODE="{code}")',
                "pageNumber": str(page),
                "pageSize": "20",
                "sortColumns": "SECURITY_CODE",
                "sortTypes": "1",
            },
        )
        result = body.get("result")
        if not isinstance(result, dict):
            break
        batch = result.get("data") or []
        if not isinstance(batch, list) or not batch:
            break
        rows.extend(item for item in batch if isinstance(item, dict))
        total = parse_int(result.get("count")) or total
        if index_name is None and rows:
            index_name = parse_str(rows[0].get("INDEX_NAME"))
        if total and len(rows) >= total:
            break
    if not rows:
        raise SourcePayloadError(f"no index constituents for {code!r}.")
    out: list[IndexConstituentRecord] = []
    seen: set[str] = set()
    for row in rows:
        stock_code = parse_str(row.get("SECURITY_CODE"))
        if stock_code is None or stock_code in seen:
            continue
        seen.add(stock_code)
        market = MarketType.SH if stock_code.startswith("6") else MarketType.SZ
        out.append(
            IndexConstituentRecord(
                secid=SecID(market, stock_code),
                code=stock_code,
                name=parse_str(row.get("SECURITY_NAME_ABBR")),
                trade_date=parse_source_date(row.get("TRADE_DATE")),
            )
        )
    return IndexConstituents(
        ok=True,
        source=SOURCE_KEY,
        index_code=code,
        index_name=index_name,
        num_constituents=len(out),
        constituents=out,
    )
