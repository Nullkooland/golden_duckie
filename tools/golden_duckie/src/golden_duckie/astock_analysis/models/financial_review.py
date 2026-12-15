"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date
from enum import StrEnum
from typing import Literal

from golden_duckie.astock_data.models import CompanyType, FiscalQuarter
from golden_duckie.core.types import SecID

from .quality import CheckStatus, ReviewCategory


@dataclass(frozen=True, slots=True)
class ReviewFinding:
    """One finding of a periodic-report review."""

    category: ReviewCategory
    finding_code: str
    label: str
    status: CheckStatus
    detail: str


class FinancialReviewStatus(StrEnum):
    """Availability of a periodic-report review."""

    OK = "ok"
    NO_DATA = "no_data"


@dataclass(frozen=True)
class FinancialReview:
    """Periodic-report review result, available or unavailable."""

    ok: bool
    secid: SecID
    status: FinancialReviewStatus
    name: str | None
    industry: CompanyType | None
    period: FiscalQuarter | None
    report_date: Date | None
    notice_date: Date | None
    consistency_ok: bool
    findings: list[ReviewFinding]
    warning_finding_codes: list[str]
    as_of: Date
    card_hint: str

    def __post_init__(self) -> None:
        if self.ok != (self.status is FinancialReviewStatus.OK):
            raise ValueError("ok must match financial-review status")


@dataclass(frozen=True, slots=True)
class FinancialReviewBatchSuccess:
    """One successful financial-review item."""

    secid: SecID
    ok: Literal[True]
    review: FinancialReview


@dataclass(frozen=True, slots=True)
class FinancialReviewBatchFailure:
    """One failed financial-review item."""

    secid: SecID
    ok: Literal[False]
    error: str


type FinancialReviewBatchItem = FinancialReviewBatchSuccess | FinancialReviewBatchFailure


@dataclass(frozen=True)
class FinancialReviewBatch:
    """Batch earnings-season financial review over multiple A-share stocks."""

    ok: bool
    num_items_total: int
    num_items_succeeded: int
    num_items_failed: int
    items: list[FinancialReviewBatchItem]
