"""Wire-level response views for portfolio results."""

from dataclasses import dataclass

from golden_duckie.portfolio.models import (
    CashflowPlan,
    DocumentAudit,
    GlidePath,
    LedgerAppendSummary,
    LedgerBackup,
    LedgerBaseline,
    LedgerReport,
    LedgerSnapshot,
    LedgerVerification,
    MADeviation,
    MigrationPlan,
    PortfolioValuation,
    RebalancePlan,
    ReconciliationReport,
    TriggerCheck,
)


@dataclass(frozen=True)
class DocumentAuditView(DocumentAudit):
    markdown: str = ""


@dataclass(frozen=True)
class PortfolioValuationView(PortfolioValuation):
    markdown: str = ""


@dataclass(frozen=True)
class MADeviationView(MADeviation):
    markdown: str = ""


@dataclass(frozen=True)
class GlidePathView(GlidePath):
    markdown: str = ""


@dataclass(frozen=True)
class RebalancePlanView(RebalancePlan):
    markdown: str = ""


@dataclass(frozen=True)
class CashflowPlanView(CashflowPlan):
    markdown: str = ""


@dataclass(frozen=True)
class TriggerCheckView(TriggerCheck):
    markdown: str = ""


@dataclass(frozen=True)
class MigrationPlanView(MigrationPlan):
    markdown: str = ""


@dataclass(frozen=True)
class LedgerAppendSummaryView(LedgerAppendSummary):
    markdown: str = ""


@dataclass(frozen=True)
class LedgerSnapshotView(LedgerSnapshot):
    markdown: str = ""


@dataclass(frozen=True)
class LedgerBackupView(LedgerBackup):
    markdown: str = ""


@dataclass(frozen=True)
class LedgerReportView(LedgerReport):
    markdown: str = ""


@dataclass(frozen=True)
class LedgerBaselineView(LedgerBaseline):
    markdown: str = ""


@dataclass(frozen=True)
class LedgerVerificationView(LedgerVerification):
    markdown: str = ""


@dataclass(frozen=True)
class ReconciliationReportView(ReconciliationReport):
    markdown: str = ""


__all__ = [
    "CashflowPlanView",
    "DocumentAuditView",
    "GlidePathView",
    "LedgerAppendSummaryView",
    "LedgerBackupView",
    "LedgerBaselineView",
    "LedgerReportView",
    "LedgerSnapshotView",
    "LedgerVerificationView",
    "MADeviationView",
    "MigrationPlanView",
    "PortfolioValuationView",
    "RebalancePlanView",
    "ReconciliationReportView",
    "TriggerCheckView",
]
