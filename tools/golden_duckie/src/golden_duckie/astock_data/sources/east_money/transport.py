"""Provider module."""

from __future__ import annotations

from typing import Any

from golden_duckie.core.errors import SourcePayloadError
from golden_duckie.core.http import get_json

from .common import (
    _DATACENTER_HOST,
    _DATACENTER_PATH,
    _HEADERS,
)


async def _get_json(
    url: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """JSON GET with the EastMoney referer/accept headers."""
    return await get_json(url, params=params, headers=_HEADERS)


async def _get_datacenter(
    report: str,
    *,
    columns: str = "ALL",
    filter_expr: str | None = None,
    sort: tuple[str, str] = ("UPDATE_DATE", "-1"),
    limit: int = 50,
    quote_columns: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch rows from the EastMoney datacenter report API."""
    params = {
        "reportName": report,
        "columns": columns,
        "pageNumber": "1",
        "pageSize": str(limit),
        "sortColumns": sort[0],
        "sortTypes": sort[1],
        "source": "WEB",
        "client": "WEB",
    }
    if filter_expr is not None and filter_expr != "":
        params["filter"] = filter_expr
    if quote_columns is not None and quote_columns != "":
        params["quoteColumns"] = quote_columns
    body = await _get_json(f"{_DATACENTER_HOST}/{_DATACENTER_PATH}", params)
    if body.get("success") is False:
        message = str(body.get("message") or "unknown error")
        if "为空" in message:
            return []
        raise SourcePayloadError(f"EastMoney datacenter request failed: {message}")
    result = body.get("result")
    rows = result.get("data") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]
