"""Workflow layer for capital-return inputs and calculations."""

import asyncio
import logging
from dataclasses import dataclass, replace
from datetime import date as Date

from golden_duckie.astock_analysis import (
    capital_return,
    capital_sensitivity,
)
from golden_duckie.astock_analysis.models import (
    BetaProfile,
    BetaProvenance,
    BetaShrinkage,
    BetaSource,
    BetaWeighting,
    CostOfDebtSource,
)
from golden_duckie.astock_analysis.presenters import capital_return as capital_return_presenter
from golden_duckie.astock_analysis.presenters import (
    capital_sensitivity as capital_sensitivity_presenter,
)
from golden_duckie.astock_analysis.presenters.responses import (
    CapitalReturnView,
    CapitalSensitivityView,
)
from golden_duckie.astock_data.analysis_inputs import load_ah_market_data, load_capital_data
from golden_duckie.astock_data.models import (
    BalanceDetail,
    CompanyType,
    FinancialReport,
)
from golden_duckie.core.errors import GoldenDuckieError
from golden_duckie.core.types import SecID
from golden_duckie.core.views import build_view
from golden_duckie.workflows.market import estimate_beta_local

log = logging.getLogger(__name__)

_CHINA_ERP_DEFAULT: float = 5.1e-2
_CHINA_ERP_AS_OF: Date = Date(2026, 12, 31)


@dataclass(frozen=True, slots=True)
class CapitalInputs:
    company_type: CompanyType | None
    financial: FinancialReport
    balance: BalanceDetail
    quote_name: str | None
    market_value_equity: float | None
    debt: float | None
    risk_free: float | None
    erp: float
    beta_value: float | None
    beta_source: BetaProvenance
    cost_of_debt: float | None
    cost_of_debt_source: CostOfDebtSource
    warnings: list[str]


async def load_capital_inputs(
    secid: SecID,
    *,
    periods: int,
    beta: float | None,
    equity_risk_premium: float | None,
    risk_free: float | None,
    cost_of_debt: float | None,
    beta_weighting: BetaWeighting,
    ewma_half_life: float,
    beta_shrinkage: BetaShrinkage,
    industry_prior_beta: float | None,
    prior_variance: float,
    beta_profile: BetaProfile,
) -> CapitalInputs:
    data = await load_capital_data(secid, periods=periods, risk_free=risk_free)
    company_type = data.company_type
    financial = data.financial
    balance = data.balance
    quote = data.quote
    hk_secid = data.hk_secid
    warnings: list[str] = []
    if equity_risk_premium is None:
        erp = _CHINA_ERP_DEFAULT
        warnings.append(f"china_erp_defaulted;value={erp};as_of={_CHINA_ERP_AS_OF}")
    else:
        erp = equity_risk_premium
    rf = risk_free if risk_free is not None else data.treasury_y10
    if rf is None:
        warnings.append("risk_free_rate_unavailable")
    beta_value = beta
    beta_source = BetaProvenance(kind=BetaSource.INPUT)
    if beta_value is None:
        try:
            beta_est = await estimate_beta_local(
                secid,
                weighting=beta_weighting,
                ewma_half_life=ewma_half_life,
                shrinkage_method=beta_shrinkage,
                industry_prior_beta=industry_prior_beta,
                prior_variance=prior_variance,
                profile=beta_profile,
            )
        except GoldenDuckieError as exc:
            log.warning("local beta estimate unavailable for %s: %s", secid, exc)
            beta_est = None
        if beta_est is not None and beta_est.adjusted_beta is not None:
            beta_value = beta_est.adjusted_beta
            beta_source = BetaProvenance(
                kind=BetaSource.LOCAL_ESTIMATE,
                frequency=beta_est.frequency,
                window=beta_est.window,
                shrinkage=beta_est.shrinkage_method,
                weighting=beta_est.weighting,
            )
            warnings.extend(beta_est.warnings)
        else:
            beta_value = 1.0
            beta_source = BetaProvenance(kind=BetaSource.DEFAULT_ONE)
            warnings.append("beta_not_supplied_and_local_data_unavailable;using_1.0")
    debt = balance.rows[0].interest_bearing_debt if balance.rows else None
    if cost_of_debt is not None:
        cost_of_debt_source = CostOfDebtSource.INPUT
    elif debt is not None and debt > 0:
        computed = capital_return.estimate_cost_of_debt(financial, balance)
        if computed is not None:
            cost_of_debt = computed
            cost_of_debt_source = CostOfDebtSource.INTEREST_EXPENSE_OVER_AVG_INTEREST_BEARING_DEBT
        elif rf is not None:
            cost_of_debt = rf + 1.5e-2
            cost_of_debt_source = CostOfDebtSource.RISK_FREE_PLUS_150BP_FALLBACK
            warnings.append("cost_of_debt_missing;using_risk_free_plus_150bp")
        else:
            cost_of_debt = None
            cost_of_debt_source = CostOfDebtSource.MISSING_INTEREST_EXPENSE
    else:
        cost_of_debt_source = CostOfDebtSource.NOT_APPLICABLE_NO_DEBT
    market_value_equity = quote.total_market_cap
    if hk_secid is not None:
        try:
            ah_data = await load_ah_market_data(secid, hk_secid, a_quote=quote)
            share_struct = ah_data.share_struct
            if share_struct is None:
                warnings.append("a_plus_h_share_structure_unavailable;fallback_quote_market_cap")
            else:
                metrics = capital_return.compute_ah_market_metrics(
                    a_price=ah_data.a_quote.price,
                    h_price=ah_data.h_quote.price,
                    hkd_cny_rate=ah_data.fx_rate,
                    a_shares=share_struct.total_a_shares,
                    h_shares=share_struct.h_free_shares,
                )
                ah_value = metrics.combined_market_cap_cny
                if ah_value is not None and ah_value > 0:
                    market_value_equity = ah_value
                    warnings.append("a_plus_h_equity_market_cap_split")
                else:
                    warnings.append(
                        "a_plus_h_equity_market_cap_unavailable;fallback_quote_market_cap"
                    )
        except GoldenDuckieError as exc:
            log.warning(
                "A/H market cap inputs unavailable for %s (%s); falling back to quote market cap",
                secid,
                exc,
            )
            warnings.append("a_plus_h_equity_market_cap_failed;fallback_quote_market_cap")
    return CapitalInputs(
        company_type=company_type,
        financial=financial,
        balance=balance,
        quote_name=quote.name,
        market_value_equity=market_value_equity,
        debt=debt,
        risk_free=rf,
        erp=erp,
        beta_value=beta_value,
        beta_source=beta_source,
        cost_of_debt=cost_of_debt,
        cost_of_debt_source=cost_of_debt_source,
        warnings=warnings,
    )


async def compute_roic_wacc(
    secid: SecID,
    *,
    periods: int = 20,
    beta: float | None = None,
    equity_risk_premium: float | None = None,
    risk_free: float | None = None,
    cost_of_debt: float | None = None,
    beta_weighting: BetaWeighting = BetaWeighting.EQUAL,
    ewma_half_life: float = 63.0,
    beta_shrinkage: BetaShrinkage = BetaShrinkage.AUTO,
    industry_prior_beta: float | None = None,
    prior_variance: float = 0.25,
    beta_profile: BetaProfile = BetaProfile.STANDARD,
) -> CapitalReturnView:
    inputs = await load_capital_inputs(
        secid,
        periods=periods,
        beta=beta,
        equity_risk_premium=equity_risk_premium,
        risk_free=risk_free,
        cost_of_debt=cost_of_debt,
        beta_weighting=beta_weighting,
        ewma_half_life=ewma_half_life,
        beta_shrinkage=beta_shrinkage,
        industry_prior_beta=industry_prior_beta,
        prior_variance=prior_variance,
        beta_profile=beta_profile,
    )
    return await asyncio.to_thread(_compute_roic_wacc_result, secid, inputs)


async def compute_capital_return_sensitivity(
    secid: SecID,
    *,
    periods: int = 20,
    beta: float | None = None,
    equity_risk_premium: float | None = None,
    risk_free: float | None = None,
    cost_of_debt: float | None = None,
    beta_weighting: BetaWeighting = BetaWeighting.EQUAL,
    ewma_half_life: float = 63.0,
    beta_shrinkage: BetaShrinkage = BetaShrinkage.AUTO,
    industry_prior_beta: float | None = None,
    prior_variance: float = 0.25,
    beta_profile: BetaProfile = BetaProfile.STANDARD,
) -> CapitalSensitivityView:
    inputs = await load_capital_inputs(
        secid,
        periods=periods,
        beta=beta,
        equity_risk_premium=equity_risk_premium,
        risk_free=risk_free,
        cost_of_debt=cost_of_debt,
        beta_weighting=beta_weighting,
        ewma_half_life=ewma_half_life,
        beta_shrinkage=beta_shrinkage,
        industry_prior_beta=industry_prior_beta,
        prior_variance=prior_variance,
        beta_profile=beta_profile,
    )
    return await asyncio.to_thread(_compute_sensitivity_result, secid, inputs)


def _compute_roic_wacc_result(secid: SecID, inputs: CapitalInputs) -> CapitalReturnView:
    roic = capital_return.compute_nopat_roic(secid, inputs.financial, inputs.balance)
    roic = replace(roic, warning_details=capital_return.build_warning_details(roic.warnings))
    wacc = capital_return.compute_wacc(
        secid,
        name=inputs.financial.name or inputs.quote_name,
        as_of=roic.as_of,
        industry=inputs.company_type,
        market_value_equity=inputs.market_value_equity,
        interest_bearing_debt=inputs.debt,
        tax_rate=roic.effective_tax_rate,
        risk_free=inputs.risk_free,
        equity_risk_premium=inputs.erp,
        beta=inputs.beta_value,
        beta_source=inputs.beta_source,
        cost_of_debt=inputs.cost_of_debt,
        cost_of_debt_source=inputs.cost_of_debt_source,
        warnings=inputs.warnings,
    )
    wacc = replace(wacc, warning_details=capital_return.build_warning_details(wacc.warnings))
    result = capital_return.compute_return(
        secid,
        name=inputs.financial.name or inputs.quote_name,
        financial=inputs.financial,
        balance=inputs.balance,
        wacc=wacc,
    )
    return build_view(
        CapitalReturnView,
        result,
        markdown=capital_return_presenter.render_capital_return(result),
    )


def _compute_sensitivity_result(secid: SecID, inputs: CapitalInputs) -> CapitalSensitivityView:
    roic = capital_return.compute_nopat_roic(secid, inputs.financial, inputs.balance)
    result = capital_sensitivity.compute_sensitivity(
        secid,
        name=inputs.financial.name or inputs.quote_name,
        as_of=roic.as_of,
        industry=inputs.company_type,
        market_value_equity=inputs.market_value_equity,
        interest_bearing_debt=inputs.debt,
        tax_rate=roic.effective_tax_rate,
        beta=inputs.beta_value,
        beta_source=inputs.beta_source,
        risk_free=inputs.risk_free,
        equity_risk_premium=inputs.erp,
        cost_of_debt=inputs.cost_of_debt,
        cost_of_debt_source=inputs.cost_of_debt_source,
        roic_ttm=roic.roic_ttm,
        roic_fy=roic.roic_fy,
        roic_normalized=roic.roic_normalized,
        warnings=inputs.warnings,
    )
    return build_view(
        CapitalSensitivityView,
        result,
        markdown=capital_sensitivity_presenter.render_capital_sensitivity(result),
    )
