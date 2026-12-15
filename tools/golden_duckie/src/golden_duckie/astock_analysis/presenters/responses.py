"""Wire-level response views for astock_analysis results."""

from dataclasses import dataclass

from golden_duckie.astock_analysis.models import (
    NOPAT_ROIC,
    WACC,
    AHShareSnapshot,
    ArithmeticEvaluation,
    BetaEstimate,
    BetaHistory,
    CapitalReturn,
    CapitalSensitivity,
    CrossValidation,
    FinancialReview,
    FinancialReviewBatch,
    ForecastComparison,
    ImpliedERP,
    ImpliedExpectations,
    IndicatorAnalysis,
    LevelDistance,
    MarketCapVerification,
    NormalizedEarnings,
    PerformanceComparison,
    QualityScreen,
    QualityScreenBatch,
    ResearchForecastAggregate,
    ScenarioValuation,
    TerminalValue,
    ValuationRatiosVerification,
    WindowStats,
)


@dataclass(frozen=True)
class BetaEstimateView(BetaEstimate):
    markdown: str = ""


@dataclass(frozen=True)
class BetaHistoryView(BetaHistory):
    markdown: str = ""


@dataclass(frozen=True)
class NOPAT_ROICView(NOPAT_ROIC):
    markdown: str = ""


@dataclass(frozen=True)
class WACCView(WACC):
    markdown: str = ""


@dataclass(frozen=True)
class CapitalReturnView(CapitalReturn):
    markdown: str = ""


@dataclass(frozen=True)
class CapitalSensitivityView(CapitalSensitivity):
    markdown: str = ""


@dataclass(frozen=True)
class AHShareSnapshotView(AHShareSnapshot):
    markdown: str = ""


@dataclass(frozen=True)
class ResearchForecastAggregateView(ResearchForecastAggregate):
    markdown: str = ""


@dataclass(frozen=True)
class ForecastComparisonView(ForecastComparison):
    markdown: str = ""


@dataclass(frozen=True)
class FinancialReviewView(FinancialReview):
    markdown: str = ""


@dataclass(frozen=True)
class FinancialReviewBatchView(FinancialReviewBatch):
    markdown: str = ""


@dataclass(frozen=True)
class ImpliedERPView(ImpliedERP):
    markdown: str = ""


@dataclass(frozen=True)
class NormalizedEarningsView(NormalizedEarnings):
    markdown: str = ""


@dataclass(frozen=True)
class QualityScreenView(QualityScreen):
    markdown: str = ""


@dataclass(frozen=True)
class QualityScreenBatchView(QualityScreenBatch):
    markdown: str = ""


@dataclass(frozen=True)
class IndicatorAnalysisView(IndicatorAnalysis):
    markdown: str = ""


@dataclass(frozen=True)
class WindowStatsView(WindowStats):
    markdown: str = ""


@dataclass(frozen=True)
class LevelDistanceView(LevelDistance):
    markdown: str = ""


@dataclass(frozen=True)
class PerformanceComparisonView(PerformanceComparison):
    markdown: str = ""


@dataclass(frozen=True)
class TerminalValueView(TerminalValue):
    markdown: str = ""


@dataclass(frozen=True)
class ImpliedExpectationsView(ImpliedExpectations):
    markdown: str = ""


@dataclass(frozen=True)
class MarketCapVerificationView(MarketCapVerification):
    markdown: str = ""


@dataclass(frozen=True)
class ValuationRatiosVerificationView(ValuationRatiosVerification):
    markdown: str = ""


@dataclass(frozen=True)
class CrossValidationView(CrossValidation):
    markdown: str = ""


@dataclass(frozen=True)
class ScenarioValuationView(ScenarioValuation):
    markdown: str = ""


@dataclass(frozen=True)
class ArithmeticEvaluationView(ArithmeticEvaluation):
    markdown: str = ""


__all__ = [
    "AHShareSnapshotView",
    "ArithmeticEvaluationView",
    "BetaEstimateView",
    "BetaHistoryView",
    "CapitalReturnView",
    "CapitalSensitivityView",
    "CrossValidationView",
    "FinancialReviewBatchView",
    "FinancialReviewView",
    "ForecastComparisonView",
    "ImpliedERPView",
    "ImpliedExpectationsView",
    "IndicatorAnalysisView",
    "LevelDistanceView",
    "MarketCapVerificationView",
    "NOPAT_ROICView",
    "NormalizedEarningsView",
    "PerformanceComparisonView",
    "QualityScreenBatchView",
    "QualityScreenView",
    "ResearchForecastAggregateView",
    "ScenarioValuationView",
    "TerminalValueView",
    "ValuationRatiosVerificationView",
    "WACCView",
    "WindowStatsView",
]
