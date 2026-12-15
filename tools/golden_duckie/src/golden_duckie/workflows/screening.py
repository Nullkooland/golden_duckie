"""Workflow layer for quality screening and financial report review."""

import asyncio
import logging

from golden_duckie.astock_analysis import financial_review, quality
from golden_duckie.astock_analysis.models import (
    FinancialReviewBatch,
    FinancialReviewBatchFailure,
    FinancialReviewBatchItem,
    FinancialReviewBatchSuccess,
    QualityScreenBatch,
    QualityScreenBatchFailure,
    QualityScreenBatchItem,
    QualityScreenBatchSuccess,
)
from golden_duckie.astock_analysis.presenters import financial_review as review_presenter
from golden_duckie.astock_analysis.presenters import quality as quality_presenter
from golden_duckie.astock_analysis.presenters.responses import (
    FinancialReviewBatchView,
    FinancialReviewView,
    QualityScreenBatchView,
    QualityScreenView,
)
from golden_duckie.astock_data.analysis_inputs import load_quality_inputs, load_review_inputs
from golden_duckie.astock_data.models import FinancialReport, FiscalQuarter
from golden_duckie.core.async_utils import raise_first_exception
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError
from golden_duckie.core.types import SecID
from golden_duckie.core.views import build_view

log = logging.getLogger(__name__)


def _log_batch_summary(
    kind: str, num_items_total: int, num_items_succeeded: int, num_items_failed: int
) -> None:
    if num_items_failed:
        log.warning(
            "%s batch finished total=%d succeeded=%d failed=%d",
            kind,
            num_items_total,
            num_items_succeeded,
            num_items_failed,
        )
    else:
        log.info(
            "%s batch finished total=%d succeeded=%d failed=0",
            kind,
            num_items_total,
            num_items_succeeded,
        )


async def screen_quality_one(secid: SecID, *, thin_margin_model: bool) -> QualityScreenView:
    inputs = await load_quality_inputs(secid)
    screen = await asyncio.to_thread(
        quality.screen_stock,
        inputs.financial,
        inputs.balance,
        dividends=inputs.dividends,
        thin_margin_model=thin_margin_model,
    )
    return build_view(
        QualityScreenView,
        screen,
        markdown=quality_presenter.render_quality_screen(screen),
    )


async def screen_quality_batch(
    secids: list[SecID], *, thin_margin_model: bool, max_num_concurrent_tasks: int
) -> QualityScreenBatchView:
    if max_num_concurrent_tasks < 1:
        raise InvalidInputError("max_num_concurrent_tasks must be at least 1")
    semaphore = asyncio.Semaphore(max_num_concurrent_tasks)

    async def screen_one(secid: SecID) -> QualityScreenBatchItem:
        async with semaphore:
            try:
                result = await screen_quality_one(secid, thin_margin_model=thin_margin_model)
            except GoldenDuckieError as exc:
                log.warning("quality screen failed for %s: %s", secid, exc)
                return QualityScreenBatchFailure(secid=secid, ok=False, error=str(exc))
            return QualityScreenBatchSuccess(secid=secid, ok=True, screen=result)

    try:
        async with asyncio.TaskGroup() as task_group:
            tasks = [task_group.create_task(screen_one(secid)) for secid in secids]
    except* Exception as error_group:
        raise_first_exception(error_group)
    items = [task.result() for task in tasks]
    num_items_succeeded = sum(1 for item in items if isinstance(item, QualityScreenBatchSuccess))
    num_items_failed = len(items) - num_items_succeeded
    _log_batch_summary("quality screen", len(items), num_items_succeeded, num_items_failed)
    batch = QualityScreenBatch(
        ok=num_items_succeeded == len(items),
        num_items_total=len(items),
        num_items_succeeded=num_items_succeeded,
        num_items_failed=num_items_failed,
        items=items,
    )
    return build_view(
        QualityScreenBatchView,
        batch,
        markdown=quality_presenter.build_batch_markdown(items),
    )


def _review_with_markdown(
    financial: FinancialReport,
    period: FiscalQuarter | None,
) -> FinancialReviewView:
    review = financial_review.review_report(financial, period)
    return build_view(
        FinancialReviewView,
        review,
        markdown=review_presenter.render_review(review, financial),
    )


async def review_financial_report(
    secid: SecID,
    *,
    periods: int = 8,
    period: FiscalQuarter | None = None,
) -> FinancialReviewView:
    financial = await load_review_inputs(secid, periods)
    return await asyncio.to_thread(_review_with_markdown, financial, period)


async def review_financial_reports_batch(
    secids: list[SecID],
    *,
    periods: int = 8,
    period: FiscalQuarter | None = None,
    max_num_concurrent_tasks: int = 4,
) -> FinancialReviewBatchView:
    if max_num_concurrent_tasks < 1:
        raise InvalidInputError("max_num_concurrent_tasks must be at least 1")
    semaphore = asyncio.Semaphore(max_num_concurrent_tasks)

    async def review_one(secid: SecID) -> FinancialReviewBatchItem:
        async with semaphore:
            try:
                financial = await load_review_inputs(secid, periods)
                review = await asyncio.to_thread(_review_with_markdown, financial, period)
            except GoldenDuckieError as exc:
                log.warning("financial review failed for %s: %s", secid, exc)
                return FinancialReviewBatchFailure(secid=secid, ok=False, error=str(exc))
            return FinancialReviewBatchSuccess(secid=secid, ok=True, review=review)

    try:
        async with asyncio.TaskGroup() as task_group:
            tasks = [task_group.create_task(review_one(secid)) for secid in secids]
    except* Exception as error_group:
        raise_first_exception(error_group)
    items = [task.result() for task in tasks]
    num_items_succeeded = sum(1 for item in items if isinstance(item, FinancialReviewBatchSuccess))
    num_items_failed = len(items) - num_items_succeeded
    _log_batch_summary("financial review", len(items), num_items_succeeded, num_items_failed)
    batch = FinancialReviewBatch(
        ok=num_items_succeeded == len(items),
        num_items_total=len(items),
        num_items_succeeded=num_items_succeeded,
        num_items_failed=num_items_failed,
        items=items,
    )
    return build_view(
        FinancialReviewBatchView,
        batch,
        markdown=review_presenter.build_batch_markdown(items),
    )


__all__ = [
    "review_financial_report",
    "review_financial_reports_batch",
    "screen_quality_batch",
    "screen_quality_one",
]
