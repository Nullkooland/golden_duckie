"""Local financial snapshot cache round-trip, TTL, refresh and corruption tests."""

import asyncio
import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date as Date
from datetime import datetime as DateTime
from datetime import timedelta as TimeDelta
from pathlib import Path

import pytest

from golden_duckie.astock_data.models import (
    BalanceDetail,
    FinancialIndicatorRow,
    FinancialIndicators,
    FinancialReport,
    FinancialSummaryRow,
    FiscalQuarter,
)
from golden_duckie.astock_data.stock import financials
from golden_duckie.astock_data.storage.sidecar import SIDECAR_SCHEMA_VERSION
from golden_duckie.core.config import reset_settings_cache
from golden_duckie.core.types import MarketType, SecID

SECID = SecID(MarketType.SH, "600941")
NOW = DateTime.fromisoformat("2026-12-23T12:00:00+08:00")


@pytest.fixture(autouse=True)
def _isolated_data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setenv("GOLDEN_DUCKIE_DATA_DIR", str(tmp_path / "data"))
    reset_settings_cache()
    yield
    reset_settings_cache()


def _financial_report() -> FinancialReport:
    return FinancialReport(
        ok=True,
        secid=SECID,
        name="测试移动",
        industry=None,
        unit="CNY",
        num_rows=1,
        summary=[
            FinancialSummaryRow(
                period=FiscalQuarter(2025, 4),
                report_date=Date(2025, 12, 31),
                notice_date=Date(2026, 3, 20),
                revenue=1_000.0,
                revenue_text="1000.00亿",
                revenue_yoy=1.5e-2,
                revenue_qoq=None,
                net_profit=120.0,
                net_profit_text="",
                net_profit_yoy=2.5e-2,
                net_profit_qoq=None,
                eps=6.0,
                bps=64.0,
                roe=9.9e-2,
                gross_margin=0.29,
                operating_cashflow_per_share=8.0,
            )
        ],
        income=[],
        balance=[],
        cashflow=[],
        source="sina",
    )


def _balance_detail() -> BalanceDetail:
    return BalanceDetail(
        ok=True,
        secid=SECID,
        name="测试移动",
        unit="CNY",
        num_rows=0,
        rows=[],
        source="east_money",
    )


def _indicators() -> FinancialIndicators:
    return FinancialIndicators(
        ok=True,
        secid=SECID,
        name="测试移动",
        unit="CNY",
        num_rows=1,
        rows=[
            FinancialIndicatorRow(
                period=FiscalQuarter(2026, 3),
                report_date=Date(2026, 9, 30),
                notice_date=Date(2026, 10, 25),
                roic=7.48e-2,
                roic_yoy=-5e-3,
                tax_rate=0.21,
                per_ebit=5.0,
                rd_expend=20.0,
                total_share=217.08,
                roe_weighted=7.5e-2,
                gross_margin=0.291,
                net_margin=0.13,
                interest_coverage=50.0,
                fcff_forward=800.0,
                fcff_back=780.0,
            )
        ],
    )


def _cache_dir(tmp_path: Path) -> Path:
    return tmp_path / "data" / "stock" / str(SECID) / "financials"


def test_cached_financial_report_roundtrip_metadata_and_refresh(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = 0
    expected = _financial_report()

    async def fake_fetch(secid: SecID, periods: int) -> FinancialReport:
        nonlocal calls
        assert secid == SECID
        assert periods == 40
        calls += 1
        return expected

    monkeypatch.setattr(financials, "_fetch_financial_report_live", fake_fetch)
    first = asyncio.run(financials.get_report(SECID, 40))
    second = asyncio.run(financials.get_report(SECID, 40))
    refreshed = asyncio.run(financials.get_report(SECID, 40, force_refresh=True))

    assert first == expected
    assert second == expected
    assert refreshed == expected
    assert calls == 2

    ndjson_path = _cache_dir(tmp_path) / "financial_report.ndjson"
    meta_path = _cache_dir(tmp_path) / "financial_report.ndjson.meta.json"
    assert ndjson_path.exists()
    assert meta_path.exists()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["schema_version"] == SIDECAR_SCHEMA_VERSION
    assert meta["dataset"] == "financial_report"
    assert meta["identifier"] == str(SECID)
    assert meta["source"] == "sina"
    assert meta["num_rows"] == 1
    assert meta["start_date"] == "2025-12-31"
    assert meta["end_date"] == "2025-12-31"
    assert meta["extra"]["snapshot_meta"]["name"] == "测试移动"
    assert DateTime.fromisoformat(meta["updated_at"]).tzinfo is None
    rows = [json.loads(line) for line in ndjson_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    summary = rows[0]
    assert summary["_section"] == "summary"
    assert summary["period_year"] == 2025
    assert summary["period_quarter"] == 4
    assert summary["notice_date"] == "2026-03-20"


def test_cache_ttl_expiry_and_corrupt_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(financials, "SNAPSHOT_CACHE_TTL_SECONDS", 60.0)
    calls = 0
    expected = _financial_report()

    async def fake_fetch(secid: SecID, periods: int) -> FinancialReport:
        nonlocal calls
        calls += 1
        return expected

    monkeypatch.setattr(financials, "_fetch_financial_report_live", fake_fetch)
    asyncio.run(financials.get_report(SECID, 40))
    assert calls == 1

    cache_file = _cache_dir(tmp_path) / "financial_report.ndjson"
    meta_file = _cache_dir(tmp_path) / "financial_report.ndjson.meta.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    stale_at = (NOW - TimeDelta(seconds=61)).isoformat()
    meta["updated_at"] = stale_at
    meta_file.write_text(json.dumps(meta), encoding="utf-8")
    asyncio.run(financials.get_report(SECID, 40))
    assert calls == 2

    cache_file.write_text("not-json", encoding="utf-8")
    result = asyncio.run(financials.get_report(SECID, 40))
    assert result == expected
    assert calls == 3
    assert json.loads(meta_file.read_text(encoding="utf-8"))["dataset"] == "financial_report"


def test_balance_and_indicator_cache_wrappers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"balance": 0, "indicators": 0}
    balance = _balance_detail()
    indicators = _indicators()

    async def fake_balance(secid: SecID, periods: int) -> BalanceDetail:
        calls["balance"] += 1
        return balance

    async def fake_indicators(secid: SecID, periods: int) -> FinancialIndicators:
        calls["indicators"] += 1
        return indicators

    monkeypatch.setattr(financials, "_fetch_balance_detail_live", fake_balance)
    monkeypatch.setattr(financials.east_money, "fetch_financial_indicators", fake_indicators)
    assert asyncio.run(financials.get_balance_detail(SECID, 24)) == balance
    assert asyncio.run(financials.get_balance_detail(SECID, 24)) == balance
    assert asyncio.run(financials.get_indicators(SECID, 40)) == indicators
    assert asyncio.run(financials.get_indicators(SECID, 40)) == indicators
    assert calls == {"balance": 1, "indicators": 1}


def test_max_period_storage_serves_window_from_single_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = 0
    base = _financial_report()
    rows = [
        replace(
            base.summary[0],
            period=FiscalQuarter(year, 4),
            report_date=Date(year, 12, 31),
            notice_date=Date(year + 1, 3, 20),
            net_profit=float(year),
        )
        for year in (2025, 2024, 2023, 2022, 2021)
    ]
    full = replace(base, summary=rows, num_rows=len(rows))

    async def fake_fetch(secid: SecID, periods: int) -> FinancialReport:
        nonlocal calls
        calls += 1
        assert secid == SECID
        assert periods == 40
        return full

    monkeypatch.setattr(financials, "_fetch_financial_report_live", fake_fetch)
    latest_two = asyncio.run(financials.get_report(SECID, 2))
    latest_four = asyncio.run(financials.get_report(SECID, 4))
    all_rows = asyncio.run(financials.get_report(SECID, 5))

    assert calls == 1
    latest_two_years: list[int] = []
    for row in latest_two.summary:
        assert row.period is not None
        latest_two_years.append(row.period.year)
    assert latest_two_years == [2025, 2024]
    assert latest_two.num_rows == 2
    assert latest_two.has_more is True
    latest_four_years: list[int] = []
    for row in latest_four.summary:
        assert row.period is not None
        latest_four_years.append(row.period.year)
    assert latest_four_years == [2025, 2024, 2023, 2022]
    assert latest_four.num_rows == 4
    assert latest_four.has_more is True
    assert len(all_rows.summary) == 5
    assert all_rows.has_more is False
    files = sorted(path.name for path in _cache_dir(tmp_path).glob("*"))
    assert files == ["financial_report.ndjson", "financial_report.ndjson.meta.json"]


def test_zero_ttl_disables_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(financials, "SNAPSHOT_CACHE_TTL_SECONDS", 0.0)
    calls = 0

    async def fake_balance(secid: SecID, periods: int) -> BalanceDetail:
        nonlocal calls
        calls += 1
        return _balance_detail()

    monkeypatch.setattr(financials, "_fetch_balance_detail_live", fake_balance)
    asyncio.run(financials.get_balance_detail(SECID, 24))
    asyncio.run(financials.get_balance_detail(SECID, 24))
    assert calls == 2
    assert not _cache_dir(tmp_path).exists()
