"""Single-stock valuation: Gordon terminal value, implied expectations and checks.

Pure floating-point arithmetic, no network and no file writes. The caller
supplies prices, EPS, book values, discount rates and independently sourced
numbers. Percentages are decimal ratios (0.1234 means 12.34%). The discount
rate is an explicit valuation assumption (policy default 8%, range 6.5%-9.5% in
the astock_analysis skill), not a CAPM WACC; do not substitute
stock_compute_roic_wacc.wacc blindly.
"""

import math

from golden_duckie.astock_analysis.models import (
    CrossSource,
    CrossValidation,
    CrossValidationCheck,
    GrowthStatus,
    ImpliedExpectations,
    MarketCapVerification,
    ScenarioResult,
    ScenarioValuation,
    TerminalStatus,
    TerminalValue,
    ValuationRatiosVerification,
    VerificationStatus,
)
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import format_percent
from golden_duckie.core.rounding import (
    BOUNDARY_EPS,
    ZERO_EPS,
    is_near_zero,
    round_money,
    round_percent,
    round_to,
    round_unit,
)

_MIN_GORDON_SPREAD = 5e-2
_GROWTH_WARN = 5e-2
_SCENARIO_LABELS = ("乐观", "中性", "悲观")


# --------------------------------------------------------------------------- #
# terminal value & implied expectations (Gordon perpetual-growth model)
# --------------------------------------------------------------------------- #


def compute_terminal_value(
    eps: float,
    roic: float,
    growth: float,
    discount_rate: float,
    price: float | None = None,
    currency: str = "CNY",
) -> TerminalValue:
    """Gordon terminal PE ``(1 - g/ROIC) / (r - g)`` with feasibility guards.

    ``g`` is the perpetual nominal growth rate and ``r`` the discount rate; both
    must be in the same currency (the tool is CNY-native, no currency mixing).
    A spread ``r - g`` below 5pp is flagged as directional-only, and discrete
    risks (delisting, policy shocks) must be modelled as a separate scenario
    rather than folded into ``r``. ``r`` is an explicit valuation assumption,
    not a CAPM WACC; do not pass stock_compute_roic_wacc.wacc directly.
    """
    if roic <= 0:
        raise InvalidInputError("roic must be > 0")
    if growth < 0:
        raise InvalidInputError("growth must be >= 0")
    if growth >= 1:
        raise InvalidInputError("growth must be < 1")
    if discount_rate <= 0 or discount_rate >= 1:
        raise InvalidInputError("discount_rate must be in (0, 1)")
    if eps < 0:
        raise InvalidInputError("eps must be >= 0")
    if price is not None and price <= 0:
        raise InvalidInputError("price must be > 0")

    spread = discount_rate - growth
    retention = growth / roic
    payout = 1.0 - retention
    messages: list[str] = []
    status = TerminalStatus.OK
    pe: float | None = None

    if eps <= 0:
        status = TerminalStatus.INVALID
        messages.append("EPS ≤ 0：永续增长模型不适用（亏损或零盈利）")
    if spread <= ZERO_EPS:
        status = TerminalStatus.INVALID
        messages.append("r ≤ g：分母 ≤ 0，模型失效")
    if payout <= ZERO_EPS:
        status = TerminalStatus.INVALID
        messages.append("g ≥ ROIC：派息率 ≤ 0，模型失效")

    if status is not TerminalStatus.INVALID:
        pe = payout / spread
        if spread < _MIN_GORDON_SPREAD - BOUNDARY_EPS:
            status = TerminalStatus.WARN
            bumped_pe: float | None = None
            bumped_spread = discount_rate - (growth + 5e-3)
            if bumped_spread > ZERO_EPS:
                bumped_pe = payout / bumped_spread
            extra = ""
            if bumped_pe is not None:
                extra = f"；g 再加 0.5% 时 PE 变为 {round_to(bumped_pe, 2):.2f}x"
            messages.append(
                f"分母 r−g 仅 {format_percent(spread)}，低于 5% 有效性下限，只宜作方向性参考{extra}"
            )
        if growth > _GROWTH_WARN + BOUNDARY_EPS:
            status = TerminalStatus.WARN
            messages.append("永续增速 >5%，高于长期名义增速参考，需说明依据")
    else:
        messages.append("尾部/离散风险应单列情景，不要塞进折现率 r")

    value_per_share = eps * pe if pe is not None else None
    upside: float | None = None
    if value_per_share is not None and price is not None:
        upside = value_per_share / price - 1

    message = "；".join(messages) if messages else "模型有效"
    return TerminalValue(
        ok=status is not TerminalStatus.INVALID,
        eps=eps,
        roic=roic,
        growth=growth,
        discount_rate=discount_rate,
        currency=currency,
        price=price,
        status=status,
        pe=round_unit(pe) if pe is not None else None,
        value_per_share=round_money(value_per_share) if value_per_share is not None else None,
        upside=round_percent(upside) if upside is not None else None,
        retention=retention,
        payout=payout,
        spread=spread,
        message=message,
    )


def compute_implied_expectations(
    price: float,
    eps: float,
    discount_rate: float,
    roic: float | None = None,
    num_years: int = 3,
    explicit_growth: float | None = None,
    exit_pe: float | None = None,
    currency: str = "CNY",
) -> ImpliedExpectations:
    """Reverse what the current price implies about growth / exit multiple.

    Three inversions are reported when the inputs allow:

    * perpetual growth implied by the current PE under the Gordon model
      ``g = ROIC × (1 − PE × r) / (1 − PE × ROIC)``;
    * exit PE implied by ``price / (EPS × (1 + explicit_growth)^years)``;
    * EPS CAGR implied by ``exit_pe`` over ``years``.
    """
    if price <= 0:
        raise InvalidInputError("price must be > 0")
    if discount_rate <= 0 or discount_rate >= 1:
        raise InvalidInputError("discount_rate must be in (0, 1)")
    if roic is not None and roic <= 0:
        raise InvalidInputError("roic must be > 0")
    if num_years < 1:
        raise InvalidInputError("num_years must be >= 1")
    if explicit_growth is not None and explicit_growth <= -1:
        raise InvalidInputError("explicit_growth must be > -1")
    if exit_pe is not None and exit_pe <= 0:
        raise InvalidInputError("exit_pe must be > 0")

    messages: list[str] = []
    is_valid = True
    current_pe: float | None = None
    implied_g: float | None = None
    growth_status = GrowthStatus.NOT_COMPUTED
    implied_exit: float | None = None
    implied_cagr: float | None = None

    if eps <= 0:
        is_valid = False
        messages.append("EPS ≤ 0：无法从价格反推预期")
    else:
        current_pe = price / eps
        if roic is None:
            growth_status = GrowthStatus.NOT_COMPUTED
            messages.append("未提供 ROIC：跳过永续增速反推（仅报退出 PE / 增速）")
        else:
            denominator = 1.0 - current_pe * roic
            if is_near_zero(denominator):
                growth_status = GrowthStatus.UNSTABLE
                messages.append("PE = 1/ROIC：永续反推无定义")
            else:
                implied_growth_value = roic * (1.0 - current_pe * discount_rate) / denominator
                if implied_growth_value < -ZERO_EPS:
                    growth_status = GrowthStatus.NEGATIVE
                    implied_g = implied_growth_value
                    messages.append("现价隐含永续负增长（市场按长期衰退定价）")
                elif implied_growth_value >= discount_rate - BOUNDARY_EPS:
                    growth_status = GrowthStatus.ABOVE_R
                    messages.append("隐含 g ≥ r：价格要求永续增速超过折现率，模型不收敛")
                elif implied_growth_value >= roic - BOUNDARY_EPS:
                    growth_status = GrowthStatus.ABOVE_ROIC
                    messages.append("隐含 g ≥ ROIC：留存率 ≥100%（派息为负），模型不成立")
                else:
                    growth_status = GrowthStatus.OK
                    implied_g = max(implied_growth_value, 0.0)

        if explicit_growth is not None:
            target_eps = eps * math.pow(1 + explicit_growth, num_years)
            if not is_near_zero(target_eps):
                implied_exit = price / target_eps

        if exit_pe is not None:
            target_eps = price / exit_pe
            ratio = target_eps / eps
            implied_cagr = math.pow(ratio, 1.0 / num_years) - 1.0

    return ImpliedExpectations(
        ok=is_valid,
        price=price,
        eps=eps,
        num_years=num_years,
        currency=currency,
        current_pe=round_unit(current_pe) if current_pe is not None else None,
        discount_rate=discount_rate,
        roic=roic,
        implied_perpetual_growth=implied_g,
        perpetual_growth_status=growth_status,
        explicit_growth=explicit_growth,
        implied_exit_pe=round_unit(implied_exit) if implied_exit is not None else None,
        given_exit_pe=exit_pe,
        implied_eps_cagr=implied_cagr,
        message="；".join(messages) if messages else "反推完成",
    )


# --------------------------------------------------------------------------- #
# market cap check
# --------------------------------------------------------------------------- #
def verify_market_cap(
    price: float,
    shares: float,
    reported_market_cap: float,
    currency: str = "CNY",
) -> MarketCapVerification:
    """Check reported market cap against price × total shares."""
    if price < 0 or shares < 0 or reported_market_cap < 0:
        raise InvalidInputError("price, shares and reported_market_cap must be >= 0")
    calculated = price * shares

    if is_near_zero(reported_market_cap):
        deviation = None if not is_near_zero(calculated) else 0.0
    else:
        deviation = abs((calculated - reported_market_cap) / reported_market_cap)

    if deviation is None:
        status = VerificationStatus.ERROR
        message = "报告市值为 0，无法计算相对偏差；请检查单位或股本"
    elif deviation > 5e-2 + BOUNDARY_EPS:
        status = VerificationStatus.ERROR
        message = "偏差 >5%：检查股本是否最新、单位是否一致、股价日期是否匹配"
    elif deviation > 1e-2 + BOUNDARY_EPS:
        status = VerificationStatus.WARN
        message = "偏差 1%–5%：可接受范围，但需确认股价或股本口径"
    else:
        status = VerificationStatus.OK
        message = "验证通过"

    return MarketCapVerification(
        ok=status is not VerificationStatus.ERROR,
        price=price,
        shares=shares,
        calculated_market_cap=round_money(calculated),
        reported_market_cap=round_money(reported_market_cap),
        deviation=round_percent(deviation) if deviation is not None else None,
        currency=currency,
        status=status,
        message=message,
    )


# --------------------------------------------------------------------------- #
# valuation ratios
# --------------------------------------------------------------------------- #
def verify_ratios(
    price: float,
    eps: float | None = None,
    bvps: float | None = None,
    fcf_per_share: float | None = None,
    dividend_per_share: float | None = None,
) -> ValuationRatiosVerification:
    """Compute PE, PB, ROE, P/FCF and yields from raw per-share inputs."""
    if price <= 0:
        raise InvalidInputError("price must be > 0")

    pe = earnings_yield = pb = roe = p_fcf = fcf_yield = dividend_yield = None
    if eps is not None:
        if not is_near_zero(eps):
            pe = price / eps
            earnings_yield = eps / price
        if bvps is not None and not is_near_zero(bvps):
            roe = eps / bvps
    if bvps is not None and not is_near_zero(bvps):
        pb = price / bvps
    if fcf_per_share is not None and not is_near_zero(fcf_per_share):
        p_fcf = price / fcf_per_share
        fcf_yield = fcf_per_share / price
    if dividend_per_share is not None:
        dividend_yield = dividend_per_share / price

    return ValuationRatiosVerification(
        ok=True,
        price=price,
        eps=eps,
        pe_ttm=round_to(pe, 2) if pe is not None else None,
        earnings_yield=round_percent(earnings_yield) if earnings_yield is not None else None,
        bvps=bvps,
        pb=round_to(pb, 2) if pb is not None else None,
        roe=round_percent(roe) if roe is not None else None,
        fcf_per_share=fcf_per_share,
        p_fcf=round_to(p_fcf, 2) if p_fcf is not None else None,
        fcf_yield=round_percent(fcf_yield) if fcf_yield is not None else None,
        dividend_per_share=dividend_per_share,
        dividend_yield=round_percent(dividend_yield) if dividend_yield is not None else None,
    )


# --------------------------------------------------------------------------- #
# cross-source validation
# --------------------------------------------------------------------------- #
def cross_validate_field(
    field_name: str,
    sources: list[CrossSource],
    unit: str = "",
    tolerance: float = 1e-2,
) -> CrossValidation:
    """Compare one field across independent sources against their median."""
    if not field_name.strip():
        raise InvalidInputError("field_name must not be empty")
    if tolerance < 0:
        raise InvalidInputError("tolerance must be >= 0")
    if not sources:
        raise InvalidInputError("at least one source is required")

    source_values: list[tuple[str, float]] = []
    seen: set[str] = set()
    for source_item in sources:
        source = source_item.source.strip()
        if not source:
            raise InvalidInputError("each source needs a label")
        if source in seen:
            raise InvalidInputError(f"duplicate source: {source!r}")
        seen.add(source)
        source_values.append((source, source_item.value))

    sorted_values = sorted(value for _, value in source_values)
    num_sources = len(sorted_values)
    median = (
        sorted_values[num_sources // 2]
        if num_sources % 2
        else (sorted_values[num_sources // 2 - 1] + sorted_values[num_sources // 2]) / 2
    )

    rows: list[CrossValidationCheck] = []
    all_consistent = True
    for source, value in source_values:
        if is_near_zero(median):
            deviation = None if not is_near_zero(value) else 0.0
        else:
            deviation = abs(value - median) / abs(median)
        if deviation is None or deviation > 5e-2 + BOUNDARY_EPS:
            status = VerificationStatus.ERROR
        elif deviation > 1e-2 + BOUNDARY_EPS:
            status = VerificationStatus.WARN
        else:
            status = VerificationStatus.OK
        if deviation is None or deviation > tolerance + BOUNDARY_EPS:
            all_consistent = False
        rows.append(
            CrossValidationCheck(
                source=source,
                value=round_unit(value),
                deviation=round_percent(deviation) if deviation is not None else None,
                status=status,
            )
        )

    return CrossValidation(
        ok=True,
        field=field_name,
        unit=unit,
        tolerance=tolerance,
        consensus=round_unit(median),
        all_consistent=all_consistent,
        checks=rows,
    )


# --------------------------------------------------------------------------- #
# three-scenario valuation
# --------------------------------------------------------------------------- #
def compute_scenarios(
    price: float,
    eps: float,
    growth_rates: list[float],
    exit_pes: list[float],
    num_years: int = 3,
    currency: str = "CNY",
) -> ScenarioValuation:
    """Project bull/base/bear target prices from EPS growth and exit PE."""
    if price <= 0:
        raise InvalidInputError("price must be > 0")
    if num_years < 1:
        raise InvalidInputError("num_years must be >= 1")
    if len(growth_rates) != 3 or len(exit_pes) != 3:
        raise InvalidInputError("growth_rates 和 exit_pes 必须各含 3 个值（乐观、中性、悲观）")
    if any(exit_pe <= 0 for exit_pe in exit_pes):
        raise InvalidInputError("exit_pes must be > 0")

    rows: list[ScenarioResult] = []
    for label, growth, exit_pe in zip(_SCENARIO_LABELS, growth_rates, exit_pes, strict=True):
        if growth <= -1:
            raise InvalidInputError("growth rates must be > -1")
        target_eps = eps * (1 + growth) ** num_years
        target_price = target_eps * exit_pe
        if not math.isfinite(target_eps) or not math.isfinite(target_price):
            raise InvalidInputError("scenario projection is not finite")
        upside = target_price / price - 1
        rows.append(
            ScenarioResult(
                name=label,
                growth=round_percent(growth),
                exit_pe=round_unit(exit_pe),
                target_eps=round_unit(target_eps),
                target_price=round_unit(target_price),
                upside=round_percent(upside),
            )
        )

    return ScenarioValuation(
        ok=True,
        price=price,
        eps=eps,
        num_years=num_years,
        currency=currency,
        scenarios=rows,
    )
