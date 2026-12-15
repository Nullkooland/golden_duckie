"""EastMoney instrument suggestion endpoint adapter."""

from __future__ import annotations

from typing import Any

from . import transport
from .common import (
    _SEARCH_HOST,
    _SEARCH_SUGGEST_TYPE,
    _SUGGEST_PATH,
)


async def fetch_instrument_suggestions(keyword: str, max_num_results: int) -> list[dict[str, Any]]:
    """Query EastMoney's suggest endpoint (stocks, indices, funds, boards)."""
    body = await transport._get_json(
        f"{_SEARCH_HOST}/{_SUGGEST_PATH}",
        {"input": keyword, "type": _SEARCH_SUGGEST_TYPE, "count": str(max_num_results)},
    )
    table = body.get("QuotationCodeTable")
    items = table.get("Data") if isinstance(table, dict) else None
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]
