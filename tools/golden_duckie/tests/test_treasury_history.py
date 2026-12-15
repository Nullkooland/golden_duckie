import asyncio
from datetime import date
from typing import Any

import pytest

from golden_duckie.astock_data.sources import east_money


def test_fetch_cn_treasury_yield_history_pages_and_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    filler = [{"SOLAR_DATE": "2025-12-15 00:00:00", "EMM00166466": None} for _ in range(498)]
    pages = {
        1: [
            {"SOLAR_DATE": "2026-01-03 00:00:00", "EMM00166466": 1.8},
            {"SOLAR_DATE": "2026-01-02 00:00:00", "EMM00166466": 1.9},
            *filler,
        ],
        2: [
            {"SOLAR_DATE": "2025-12-31 00:00:00", "EMM00166466": 2.0},
            {"SOLAR_DATE": "2025-01-02 00:00:00", "EMM00166466": None},
        ],
    }

    async def fake_rows(*, page: int = 1, page_size: int = 5) -> list[dict[str, Any]]:
        assert page_size == 500
        return pages.get(page, [])

    monkeypatch.setattr(east_money.treasury, "_fetch_treasury_yield_rows", fake_rows)
    points = asyncio.run(east_money.fetch_cn_treasury_yield_history(start_date=date(2025, 12, 1)))
    assert [(p.date, p.y10) for p in points] == [
        (date(2025, 12, 31), 2e-2),
        (date(2026, 1, 2), 1.9e-2),
        (date(2026, 1, 3), 1.8e-2),
    ]
