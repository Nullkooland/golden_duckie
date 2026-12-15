"""WACC / ROIC sensitivity matrix around a stock's current capital inputs.

Pure functions only: the server supplies already-fetched ROIC/WACC inputs and
this module re-runs CAPM/WACC under deterministic one-driver scenarios. It is
a valuation/background stress tool, not a trigger or position-sizing rule.
"""

from collections.abc import Sequence
from datetime import date as Date

from golden_duckie.astock_analysis.capital_return import compute_wacc
from golden_duckie.astock_analysis.models import (
    WACC,
    BetaProvenance,
    CapitalSensitivity,
    CapitalSensitivityScenario,
    CostOfDebtSource,
)
from golden_duckie.astock_data.models import CompanyType
from golden_duckie.core.format import format_percent, format_signed_percent
from golden_duckie.core.parse import parse_rounded_float
from golden_duckie.core.types import SecID

_DEFAULT_ERP_SCENARIOS: tuple[float, ...] = (5.1e-2, 5.5e-2, 6e-2)
_BETA_SHIFTS: tuple[float, ...] = (-0.2, -0.1, 0.1, 0.2)
_RF_SHIFTS: tuple[float, ...] = (-5e-3, -2.5e-3, 2.5e-3, 5e-3)
_RD_SHIFTS: tuple[float, ...] = (-1e-2, -5e-3, 5e-3, 1e-2)


def _spread(roic: float | None, wacc: float | None) -> float | None:
    if roic is None or wacc is None:
        return None
    return round(roic - wacc, 4)


def _build_sensitivity_rows(
    *,
    secid: SecID,
    name: str | None,
    as_of: Date | None,
    industry: CompanyType | None,
    market_value_equity: float | None,
    interest_bearing_debt: float | None,
    tax_rate: float | None,
    beta: float | None,
    beta_source: BetaProvenance,
    risk_free: float,
    equity_risk_premium: float,
    cost_of_debt: float | None,
    cost_of_debt_source: CostOfDebtSource,
    roic_ttm: float | None,
    roic_fy: float | None,
    roic_normalized: float | None,
    erp_scenarios: Sequence[float],
    base_beta: float,
) -> list[CapitalSensitivityScenario]:
    rows: list[CapitalSensitivityScenario] = []
    seen: set[tuple[str, float, float, float, float | None]] = set()

    def add_scenario(
        driver: str,
        scenario: str,
        *,
        beta_value: float,
        erp_value: float,
        rf_value: float,
        rd_value: float | None,
        is_baseline: bool = False,
    ) -> None:
        key = (
            driver,
            round(beta_value, 4),
            round(erp_value, 4),
            round(rf_value, 4),
            None if rd_value is None else round(rd_value, 4),
        )
        if key in seen:
            return
        seen.add(key)
        result: WACC = compute_wacc(
            secid,
            name=name,
            as_of=as_of,
            industry=industry,
            market_value_equity=market_value_equity,
            interest_bearing_debt=interest_bearing_debt,
            tax_rate=tax_rate,
            risk_free=rf_value,
            equity_risk_premium=erp_value,
            beta=beta_value,
            beta_source=beta_source,
            cost_of_debt=rd_value,
            cost_of_debt_source=cost_of_debt_source,
            warnings=(),
        )
        if not result.ok or result.wacc is None or result.beta is None:
            return
        rows.append(
            CapitalSensitivityScenario(
                driver=driver,
                scenario=scenario,
                is_baseline=is_baseline,
                beta=parse_rounded_float(result.beta, 3) or 0.0,
                erp=parse_rounded_float(erp_value, 4) or 0.0,
                risk_free=parse_rounded_float(rf_value, 4) or 0.0,
                cost_of_debt=parse_rounded_float(result.cost_of_debt, 4),
                cost_of_equity=parse_rounded_float(result.cost_of_equity, 4),
                wacc=parse_rounded_float(result.wacc, 4) or 0.0,
                roic_wacc_ttm=_spread(roic_ttm, result.wacc),
                roic_wacc_fy=_spread(roic_fy, result.wacc),
                roic_wacc_normalized=_spread(roic_normalized, result.wacc),
            )
        )

    add_scenario(
        "baseline",
        "当前输入",
        beta_value=beta if beta is not None else base_beta,
        erp_value=equity_risk_premium,
        rf_value=risk_free,
        rd_value=cost_of_debt,
        is_baseline=True,
    )
    for shift in _BETA_SHIFTS:
        candidate = max(0.0, base_beta + shift)
        add_scenario(
            "beta",
            f"{shift:+.1f} → {candidate:.2f}",
            beta_value=candidate,
            erp_value=equity_risk_premium,
            rf_value=risk_free,
            rd_value=cost_of_debt,
        )
    for erp_value in erp_scenarios:
        add_scenario(
            "erp",
            f"ERP {format_percent(erp_value)}",
            beta_value=beta if beta is not None else base_beta,
            erp_value=erp_value,
            rf_value=risk_free,
            rd_value=cost_of_debt,
        )
    for shift in _RF_SHIFTS:
        candidate = max(0.0, risk_free + shift)
        add_scenario(
            "risk_free",
            f"Rf {format_signed_percent(shift)} → {format_percent(candidate)}",
            beta_value=beta if beta is not None else base_beta,
            erp_value=equity_risk_premium,
            rf_value=candidate,
            rd_value=cost_of_debt,
        )
    if interest_bearing_debt is not None and interest_bearing_debt > 0 and cost_of_debt is not None:
        for shift in _RD_SHIFTS:
            candidate = max(0.0, cost_of_debt + shift)
            add_scenario(
                "cost_of_debt",
                f"Rd {format_signed_percent(shift)} → {format_percent(candidate)}",
                beta_value=beta if beta is not None else base_beta,
                erp_value=equity_risk_premium,
                rf_value=risk_free,
                rd_value=candidate,
            )

    return rows


def compute_sensitivity(
    secid: SecID,
    *,
    name: str | None,
    as_of: Date | None,
    industry: CompanyType | None,
    market_value_equity: float | None,
    interest_bearing_debt: float | None,
    tax_rate: float | None,
    beta: float | None,
    beta_source: BetaProvenance,
    risk_free: float | None,
    equity_risk_premium: float,
    cost_of_debt: float | None,
    cost_of_debt_source: CostOfDebtSource,
    roic_ttm: float | None,
    roic_fy: float | None,
    roic_normalized: float | None,
    erp_scenarios: Sequence[float] = _DEFAULT_ERP_SCENARIOS,
    warnings: Sequence[str] = (),
) -> CapitalSensitivity:
    """Build one-driver WACC sensitivity rows and ROIC-minus-WACC spreads."""
    base_warnings = list(warnings)
    base_wacc = compute_wacc(
        secid,
        name=name,
        as_of=as_of,
        industry=industry,
        market_value_equity=market_value_equity,
        interest_bearing_debt=interest_bearing_debt,
        tax_rate=tax_rate,
        risk_free=risk_free,
        equity_risk_premium=equity_risk_premium,
        beta=beta,
        beta_source=beta_source,
        cost_of_debt=cost_of_debt,
        cost_of_debt_source=cost_of_debt_source,
        warnings=base_warnings,
    )
    if not base_wacc.ok or base_wacc.wacc is None or risk_free is None:
        rows: list[CapitalSensitivityScenario] = []
        return CapitalSensitivity(
            ok=False,
            secid=secid,
            name=name,
            as_of=as_of,
            industry=industry,
            status=base_wacc.status,
            roic_ttm=roic_ttm,
            roic_fy=roic_fy,
            roic_normalized=roic_normalized,
            baseline_wacc=base_wacc.wacc,
            baseline_cost_of_equity=base_wacc.cost_of_equity,
            baseline_roic_wacc_ttm=None,
            wacc_min=None,
            wacc_max=None,
            scenarios=rows,
            warnings=base_wacc.warnings,
        )

    rows = _build_sensitivity_rows(
        secid=secid,
        name=name,
        as_of=as_of,
        industry=industry,
        market_value_equity=market_value_equity,
        interest_bearing_debt=interest_bearing_debt,
        tax_rate=tax_rate,
        beta=beta,
        beta_source=beta_source,
        risk_free=risk_free,
        equity_risk_premium=equity_risk_premium,
        cost_of_debt=cost_of_debt,
        cost_of_debt_source=cost_of_debt_source,
        roic_ttm=roic_ttm,
        roic_fy=roic_fy,
        roic_normalized=roic_normalized,
        erp_scenarios=erp_scenarios,
        base_beta=max(0.0, beta) if beta is not None else max(0.0, base_wacc.beta or 0.0),
    )

    baseline_row = next((row for row in rows if row.is_baseline), None)
    baseline_wacc = baseline_row.wacc if baseline_row is not None else base_wacc.wacc
    baseline_coe = (
        baseline_row.cost_of_equity if baseline_row is not None else base_wacc.cost_of_equity
    )
    baseline_spread = (
        baseline_row.roic_wacc_ttm if baseline_row is not None else _spread(roic_ttm, baseline_wacc)
    )
    wacc_values = [row.wacc for row in rows]
    wacc_min = min(wacc_values) if wacc_values else None
    wacc_max = max(wacc_values) if wacc_values else None
    return CapitalSensitivity(
        ok=bool(rows) and baseline_row is not None,
        secid=secid,
        name=name,
        as_of=as_of,
        industry=industry,
        status=base_wacc.status,
        roic_ttm=roic_ttm,
        roic_fy=roic_fy,
        roic_normalized=roic_normalized,
        baseline_wacc=baseline_wacc,
        baseline_cost_of_equity=baseline_coe,
        baseline_roic_wacc_ttm=baseline_spread,
        wacc_min=wacc_min,
        wacc_max=wacc_max,
        scenarios=rows,
        warnings=base_wacc.warnings,
    )


__all__ = ["compute_sensitivity"]
