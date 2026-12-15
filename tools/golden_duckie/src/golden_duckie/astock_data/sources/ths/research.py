"""Tonghuashun F10 consensus forecast adapter."""

from __future__ import annotations

import re

from golden_duckie.astock_data.models import (
    ConsensusCoverageStatus,
    ConsensusForecast,
    ConsensusForecastYear,
)
from golden_duckie.core.errors import (
    InvalidInputError,
    SourcePayloadError,
)
from golden_duckie.core.http import get_text
from golden_duckie.core.parse import (
    parse_int,
    parse_rounded_float,
    parse_source_date,
)
from golden_duckie.core.types import SecID

from .common import (
    _THS_F10_BASE_URL,
    SOURCE_KEY,
    THS_F10_REFERER,
    _is_a_share_stock,
)
from .html import (
    _cell,
    _header_index,
    _html_name,
    _parse_html_tables,
    _scaled_100m,
)


async def fetch_eps_forecast(secid: SecID) -> ConsensusForecast:
    """Fetch Tonghuashun F10 institutional consensus EPS/net-profit forecasts."""
    if not _is_a_share_stock(secid):
        raise InvalidInputError("Tonghuashun consensus forecast supports A-share stocks only.")
    url = f"{_THS_F10_BASE_URL}/{secid.code}/worth.html"
    text = await get_text(url, referer=THS_F10_REFERER, encoding="gbk")
    summary_match = re.search(
        r"截至\s*(\d{4}-\d{2}-\d{2})\s*[，,]\s*(\d+)\s*个月以内",
        text,
    )
    as_of = parse_source_date(summary_match.group(1)) if summary_match else None
    num_lookback_months = parse_int(summary_match.group(2)) if summary_match else None
    name = _html_name(text)
    tables = _parse_html_tables(text)
    eps_table = next(
        (
            table
            for table in tables
            if "每股收益" in table.caption and _header_index(table.headers, ("年度",)) is not None
        ),
        None,
    )
    if eps_table is None:
        return ConsensusForecast(
            ok=True,
            secid=secid,
            name=name,
            source=SOURCE_KEY,
            num_forecasts=0,
            forecasts=[],
            note="同花顺 F10 未提供一致预期 EPS 表（无机构覆盖）。",
            as_of=as_of,
            num_lookback_months=num_lookback_months,
            coverage_status=ConsensusCoverageStatus.NO_COVERAGE,
        )
    net_table = next(
        (
            table
            for table in tables
            if "净利润" in table.caption and _header_index(table.headers, ("年度",)) is not None
        ),
        None,
    )
    eps_headers = eps_table.headers
    eps_year_idx = _header_index(eps_headers, ("年度",))
    eps_num_institutions_idx = _header_index(eps_headers, ("预测机构数",))
    eps_min_idx = _header_index(eps_headers, ("最小值",))
    eps_mean_idx = _header_index(eps_headers, ("均值",))
    eps_max_idx = _header_index(eps_headers, ("最大值",))
    eps_ind_idx = _header_index(eps_headers, ("行业平均",))
    net_by_year: dict[int, dict[str, float | None]] = {}
    if net_table is not None:
        net_headers = net_table.headers
        net_year_idx = _header_index(net_headers, ("年度",))
        net_min_idx = _header_index(net_headers, ("最小值",))
        net_mean_idx = _header_index(net_headers, ("均值",))
        net_max_idx = _header_index(net_headers, ("最大值",))
        net_ind_idx = _header_index(net_headers, ("行业平均",))
        for row in net_table.rows:
            year = parse_int(_cell(row, net_year_idx))
            if year is None:
                continue
            net_by_year[year] = {
                "min": _scaled_100m(_cell(row, net_min_idx)),
                "mean": _scaled_100m(_cell(row, net_mean_idx)),
                "max": _scaled_100m(_cell(row, net_max_idx)),
                "industry": _scaled_100m(_cell(row, net_ind_idx)),
            }
    forecasts: list[ConsensusForecastYear] = []
    for row in eps_table.rows:
        year = parse_int(_cell(row, eps_year_idx))
        if year is None:
            continue
        net = net_by_year.get(year, {})
        forecasts.append(
            ConsensusForecastYear(
                year=year,
                num_institutions=parse_int(_cell(row, eps_num_institutions_idx)),
                eps_min=parse_rounded_float(_cell(row, eps_min_idx), 4),
                eps_mean=parse_rounded_float(_cell(row, eps_mean_idx), 4),
                eps_max=parse_rounded_float(_cell(row, eps_max_idx), 4),
                eps_industry_avg=parse_rounded_float(_cell(row, eps_ind_idx), 4),
                net_profit_min_cny=net.get("min"),
                net_profit_mean_cny=net.get("mean"),
                net_profit_max_cny=net.get("max"),
                net_profit_industry_avg_cny=net.get("industry"),
            )
        )
    if not forecasts:
        raise SourcePayloadError(f"no usable Tonghuashun consensus EPS rows for {secid}.")
    forecasts.sort(key=lambda item: item.year)
    return ConsensusForecast(
        ok=True,
        secid=secid,
        name=name,
        source=SOURCE_KEY,
        num_forecasts=len(forecasts),
        forecasts=forecasts,
        note=(
            "Tonghuashun F10 institutional consensus; EPS in CNY per share, "
            "net profit converted from 亿元 to CNY."
        ),
        as_of=as_of,
        num_lookback_months=num_lookback_months,
        coverage_status=ConsensusCoverageStatus.COVERED,
    )


__all__ = ["fetch_eps_forecast"]
