"""Generated model submodule."""

from dataclasses import dataclass, field
from datetime import date as Date
from enum import StrEnum
from typing import Literal

from golden_duckie.astock_data.models import CompanyType
from golden_duckie.core.types import SecID


class CheckStatus(StrEnum):
    """Outcome of one check / metric."""

    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    EXEMPT = "exempt"
    INFO = "info"
    NA = "na"
    INSUFFICIENT = "insufficient"


class QualityVerdict(StrEnum):
    """Overall verdict of the de-risking quality screen."""

    PASS = "pass"
    EXEMPT_PASS = "exempt_pass"
    EXCLUDE = "exclude"


class ReviewCategory(StrEnum):
    """Section of an earnings-season report review."""

    CONSISTENCY = "consistency"
    DISCIPLINE = "discipline"
    ANOMALY = "anomaly"


@dataclass(frozen=True, slots=True)
class QualityMetric:
    """One elimination metric with value, threshold and verdict."""

    metric_code: str
    label: str
    value_text: str
    threshold: str
    status: CheckStatus
    detail: str
    reason_code: str = ""


@dataclass(frozen=True)
class QualityScreen:
    """Verdict of the 7-metric de-risking screen for one A-share stock."""

    ok: bool
    secid: SecID
    name: str | None
    industry: CompanyType | None
    as_of: Date | None
    verdict: QualityVerdict
    failed_metric_codes: list[str]
    exempted_metric_codes: list[str]
    insufficient_metric_codes: list[str]
    metrics: list[QualityMetric]
    years: list[int] = field(default_factory=list)
    manual_review_metric_codes: list[str] = field(default_factory=list)
    resolution_codes: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class QualityScreenBatchSuccess:
    """One successful quality-screen item."""

    secid: SecID
    ok: Literal[True]
    screen: QualityScreen


@dataclass(frozen=True, slots=True)
class QualityScreenBatchFailure:
    """One failed quality-screen item."""

    secid: SecID
    ok: Literal[False]
    error: str


type QualityScreenBatchItem = QualityScreenBatchSuccess | QualityScreenBatchFailure


@dataclass(frozen=True)
class QualityScreenBatch:
    """Batch quality screen over multiple A-share stocks."""

    ok: bool
    num_items_total: int
    num_items_succeeded: int
    num_items_failed: int
    items: list[QualityScreenBatchItem]
