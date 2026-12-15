"""Async boundary and structured-concurrency regression checks."""

import asyncio
import logging
from datetime import date as Date
from typing import cast

import pytest

from golden_duckie.astock_analysis.models import (
    FinancialReview,
    FinancialReviewBatch,
    FinancialReviewStatus,
)
from golden_duckie.astock_data.models import FinancialReport, FiscalQuarter
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.errors import SourceUnavailableError
from golden_duckie.core.types import MarketType, SecID
from golden_duckie.workflows import screening


def test_raise_first_exception_unwraps_nested_groups() -> None:
    leaf = ValueError("bad input")

    async def scenario() -> None:
        async def fail() -> None:
            raise leaf

        with pytest.raises(ValueError, match="bad input") as caught:
            try:
                async with asyncio.TaskGroup() as group:
                    group.create_task(fail())
            except* Exception as error_group:
                raise_first_exception(error_group)
        assert caught.value is leaf

    asyncio.run(scenario())


def test_review_financial_reports_batch_bounds_concurrency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active = 0
    max_active = 0

    async def fake_load_review_inputs(secid: SecID, periods: int) -> FinancialReport:
        del secid, periods
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        try:
            await asyncio.sleep(2e-2)
        finally:
            active -= 1
        return cast(FinancialReport, object())

    def fake_review_with_markdown(financial: FinancialReport, period: object) -> FinancialReview:
        del financial, period
        return FinancialReview(
            ok=True,
            secid=SecID(MarketType.SH, "600000"),
            status=FinancialReviewStatus.OK,
            name="测试银行",
            industry=None,
            period=FiscalQuarter(2026, 3),
            report_date=None,
            notice_date=None,
            consistency_ok=True,
            findings=[],
            warning_finding_codes=[],
            as_of=Date(2026, 12, 31),
            card_hint="test",
        )

    monkeypatch.setattr(screening, "load_review_inputs", fake_load_review_inputs)
    monkeypatch.setattr(screening, "_review_with_markdown", fake_review_with_markdown)
    secids = [SecID(MarketType.SH, f"00000{index}") for index in range(1, 7)]
    results = asyncio.run(
        screening.review_financial_reports_batch(
            secids,
            periods=8,
            period=None,
            max_num_concurrent_tasks=2,
        )
    )
    assert isinstance(results, FinancialReviewBatch)
    assert results.num_items_total == 6
    assert results.num_items_succeeded == 6
    assert results.num_items_failed == 0
    assert len(results.items) == 6
    assert max_active == 2


def test_review_financial_reports_batch_isolates_failures(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def fake_load_review_inputs(secid: SecID, periods: int) -> FinancialReport:
        del periods
        if secid.code == "000002":
            raise SourceUnavailableError("boom")
        return cast(FinancialReport, object())

    def fake_review_with_markdown(
        financial: FinancialReport,
        period: object,
    ) -> FinancialReview:
        del financial, period
        return FinancialReview(
            ok=True,
            secid=SecID(MarketType.SH, "600000"),
            status=FinancialReviewStatus.OK,
            name="测试银行",
            industry=None,
            period=FiscalQuarter(2026, 3),
            report_date=None,
            notice_date=None,
            consistency_ok=True,
            findings=[],
            warning_finding_codes=[],
            as_of=Date(2026, 12, 31),
            card_hint="test",
        )

    monkeypatch.setattr(screening, "load_review_inputs", fake_load_review_inputs)
    monkeypatch.setattr(screening, "_review_with_markdown", fake_review_with_markdown)
    with caplog.at_level(logging.WARNING, logger=screening.log.name):
        batch = asyncio.run(
            screening.review_financial_reports_batch(
                [SecID(MarketType.SH, "000001"), SecID(MarketType.SZ, "000002")],
                max_num_concurrent_tasks=2,
            )
        )
    assert any(
        "financial review batch finished total=2 succeeded=1 failed=1" in record.message
        for record in caplog.records
    )
    assert batch.ok is False
    assert batch.num_items_total == 2
    assert batch.num_items_succeeded == 1
    assert batch.num_items_failed == 1
    failed = next(item for item in batch.items if not item.ok)
    assert failed.error == "boom"
    assert "合计：2；成功：1；失败：1" in batch.markdown
    assert "boom" in batch.markdown


def test_review_batch_does_not_swallow_programming_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def buggy_load(secid: SecID, periods: int) -> FinancialReport:
        del secid, periods
        raise ValueError("programming bug")

    monkeypatch.setattr(screening, "load_review_inputs", buggy_load)
    with pytest.raises(ValueError, match="programming bug"):
        asyncio.run(
            screening.review_financial_reports_batch(
                [SecID(MarketType.SH, "000001")], max_num_concurrent_tasks=1
            )
        )
