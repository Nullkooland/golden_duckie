"""Generated model submodule."""

from dataclasses import dataclass
from datetime import date as Date
from typing import Annotated

from pydantic import Field

from .common import FindingSeverity, ObservationKind


@dataclass(frozen=True, slots=True)
class ReconcileFinding:
    finding_code: str
    severity: FindingSeverity
    message: str


@dataclass(frozen=True)
class ReconciliationReport:
    ok: bool
    checks_passed: bool
    num_items_checked: int
    document_date: Date | None
    snapshot_date: Date | None
    findings: list[ReconcileFinding]


@dataclass(frozen=True, slots=True)
class MarketObservation:
    """An externally fetched value used to reconcile the document market table."""

    label: Annotated[str, Field(description="Document label, e.g. 上证指数 / 牧原 / 沪深300.")]
    value: Annotated[float, Field(description="Observed value in the same unit as the document.")]
    as_of: Annotated[Date, Field(description="Observation date.")]
    source: Annotated[str, Field(description="Data source, e.g. sge / east_money / fund.")]
    kind: Annotated[
        ObservationKind,
        Field(description="Document table kind: market / stock / fund."),
    ] = ObservationKind.MARKET
    instrument_id: Annotated[str | None, Field(description="Optional secid/code for matching.")] = (
        None
    )
    change_ratio: Annotated[float | None, Field(description="Optional daily change ratio.")] = None
    tolerance: Annotated[
        float, Field(ge=0, description="Relative value tolerance ratio; default 0.005.")
    ] = 5e-3
    change_tolerance: Annotated[
        float, Field(ge=0, description="Absolute change_ratio tolerance as a decimal ratio.")
    ] = 2e-3
