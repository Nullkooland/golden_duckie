"""Workflow layer for beta, A/H snapshot and market-implied ERP."""

import asyncio
from dataclasses import replace
from datetime import date as Date

import polars as pl

from golden_duckie.astock_analysis import beta, capital_return, market_erp
from golden_duckie.astock_analysis.models import (
    AHShareSnapshot,
    BetaProfile,
    BetaShrinkage,
    BetaWeighting,
    ImpliedERP,
    ImpliedERPPoint,
)
from golden_duckie.astock_analysis.presenters import ah_snapshot as ah_presenter
from golden_duckie.astock_analysis.presenters import beta as beta_presenter
from golden_duckie.astock_analysis.presenters import market_erp as erp_presenter
from golden_duckie.astock_analysis.presenters.responses import (
    AHShareSnapshotView,
    BetaEstimateView,
    BetaHistoryView,
    ImpliedERPView,
)
from golden_duckie.astock_data.analysis_inputs import (
    MarketERPInputs,
    load_ah_snapshot_inputs,
    load_beta_frames,
    load_market_erp_inputs,
)
from golden_duckie.core.errors import InvalidInputError, SourcePayloadError
from golden_duckie.core.format import format_money
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.types import Period, SecID
from golden_duckie.core.views import build_view

_CHINA_ERP_DEFAULT: float = 5.1e-2
_CHINA_ERP_AS_OF: Date = Date(2026, 12, 31)


async def estimate_beta_local(
    secid: SecID,
    *,
    benchmark_secid: SecID | None = None,
    frequency: Period | None = None,
    window: int | None = None,
    weighting: BetaWeighting = BetaWeighting.EQUAL,
    ewma_half_life: float = 63.0,
    shrinkage_method: BetaShrinkage = BetaShrinkage.AUTO,
    industry_prior_beta: float | None = None,
    prior_variance: float = 0.25,
    profile: BetaProfile = BetaProfile.STANDARD,
) -> BetaEstimateView:
    resolved, stock_name, stock_frame, bench_frame = await load_beta_frames(secid, benchmark_secid)
    result = await asyncio.to_thread(
        beta.estimate_beta,
        secid,
        name=stock_name,
        benchmark_secid=resolved,
        stock_daily=stock_frame,
        benchmark_daily=bench_frame,
        frequency=frequency,
        window=window,
        weighting=weighting,
        ewma_half_life=ewma_half_life,
        shrinkage_method=shrinkage_method,
        industry_prior_beta=industry_prior_beta,
        prior_variance=prior_variance,
        profile=profile,
    )
    return build_view(
        BetaEstimateView,
        result,
        markdown=beta_presenter.render_beta(result),
    )


async def get_beta_history(
    secid: SecID,
    *,
    benchmark_secid: SecID | None = None,
    daily_windows: list[int] | None = None,
    weekly_window: int | None = 52,
    monthly_window: int | None = None,
    tail_points: int = 250,
) -> BetaHistoryView:
    windows = [120, 252] if daily_windows is None else daily_windows
    if not windows or len(windows) > 5 or any(window < 20 or window > 1000 for window in windows):
        raise InvalidInputError("daily_windows must contain 1-5 windows between 20 and 1000")
    resolved, stock_name, stock_frame, bench_frame = await load_beta_frames(secid, benchmark_secid)
    result = await asyncio.to_thread(
        beta.compute_beta_history,
        secid,
        name=stock_name,
        benchmark_secid=resolved,
        stock_daily=stock_frame,
        benchmark_daily=bench_frame,
        daily_windows=windows,
        weekly_window=weekly_window,
        monthly_window=monthly_window,
        tail_points=tail_points,
    )
    return build_view(
        BetaHistoryView,
        result,
        markdown=beta_presenter.render_beta_history(result),
    )


async def get_ah_share_snapshot(secid: SecID) -> AHShareSnapshotView:
    inputs = await load_ah_snapshot_inputs(secid)
    ah_data = inputs.data
    a_quote = ah_data.a_quote
    h_quote = ah_data.h_quote
    h_valuation = ah_data.h_valuation
    if h_valuation is not None:
        h_market_cap = h_valuation.h_market_cap_hkd
        h_quote = replace(
            h_quote,
            pe_ttm=h_valuation.pe_ttm,
            pb=h_valuation.pb_ttm,
            total_market_cap=int(h_market_cap) if h_market_cap is not None else None,
            total_market_cap_text=format_money(h_market_cap),
        )
    fx_rate = ah_data.fx_rate
    share_struct = ah_data.share_struct
    a_shares = share_struct.total_a_shares if share_struct is not None else None
    h_shares = share_struct.h_free_shares if share_struct is not None else None
    metrics = capital_return.compute_ah_market_metrics(
        a_price=a_quote.price,
        h_price=h_quote.price,
        hkd_cny_rate=fx_rate,
        a_shares=a_shares,
        h_shares=h_shares,
    )
    ratio = metrics.raw_price_ratio
    h_price_cny = metrics.h_price_cny
    premium = metrics.a_h_premium
    a_cap_cny = metrics.a_market_cap_cny
    h_cap_cny = metrics.h_market_cap_cny
    combined_cap_cny = metrics.combined_market_cap_cny
    warnings: list[str] = []
    if fx_rate is None:
        warnings.append("hkd_cny_rate_unavailable;premium_not_computed")
    if share_struct is None or a_shares is None or h_shares is None:
        warnings.append("share_structure_unavailable;market_cap_split_not_computed")
    if h_quote.pe_ttm is None or h_quote.pb is None:
        warnings.append("h_quote_pe_pb_missing")
    if h_valuation is None:
        warnings.append("h_quote_valuation_unavailable;pe_pb_market_cap_from_quote_only")
    elif ah_data.h_valuation_stale:
        warnings.append("h_valuation_stale;using_cached_hk_valuation")
    note = (
        "A 股以人民币、H 股以港元计价；h_price_cny 与 a_h_premium 已按 HKD/CNY 换算，"
        "raw_price_ratio 为未调汇率原始比；H 股 PE/PB/市值按最近报告期，港元口径；"
        "全部字段仅作参考，不进入组合估值/触发判断。"
    )
    markdown = ah_presenter.render_ah_share_snapshot(
        secid=secid,
        hk_secid=inputs.hk_secid,
        is_ah_tagged=inputs.is_ah_tagged,
        a_quote=a_quote,
        h_quote=h_quote,
        fx_rate=fx_rate,
        a_shares=a_shares,
        h_shares=h_shares,
        ratio=ratio,
        h_price_cny=h_price_cny,
        premium=premium,
        a_cap_cny=a_cap_cny,
        h_cap_cny=h_cap_cny,
        combined_cap_cny=combined_cap_cny,
        note=note,
    )
    result = AHShareSnapshot(
        ok=True,
        secid=secid,
        hk_secid=inputs.hk_secid,
        name=a_quote.name or h_quote.name,
        is_ah_tagged=inputs.is_ah_tagged,
        a_name=a_quote.name,
        a_price=a_quote.price,
        a_currency="CNY",
        a_change_ratio=a_quote.change_ratio,
        a_pe_ttm=a_quote.pe_ttm,
        a_pb=a_quote.pb,
        a_market_cap=a_quote.total_market_cap,
        h_name=h_quote.name,
        h_price=h_quote.price,
        h_currency="HKD",
        h_change_ratio=h_quote.change_ratio,
        h_pe_ttm=h_quote.pe_ttm,
        h_pb=h_quote.pb,
        h_market_cap=h_quote.total_market_cap,
        raw_price_ratio=ratio,
        as_of=a_quote.as_of or h_quote.as_of,
        note=note,
        hkd_cny_rate=fx_rate,
        h_price_cny=h_price_cny,
        a_h_premium=premium,
        a_shares=a_shares,
        h_shares=h_shares,
        a_market_cap_cny=a_cap_cny,
        h_market_cap_cny=h_cap_cny,
        combined_market_cap_cny=combined_cap_cny,
        warnings=warnings,
    )
    return build_view(AHShareSnapshotView, result, markdown=markdown)


def _build_implied_erp_result(
    index_code: str,
    inputs: MarketERPInputs,
    *,
    start_date: Date | None,
    end: Date,
    history_mode: bool,
) -> ImpliedERPView:
    cn_history = inputs.cn_history
    series = market_erp.build_implied_erp_frame(
        inputs.pe_points,
        cn_history.points,
        configured_erp=_CHINA_ERP_DEFAULT,
    )
    if series.is_empty():
        raise SourcePayloadError(f"no alignable CSI PE / CN10Y observations for {index_code}.")
    warnings: list[str] = []
    latest_frame = series.lazy().filter(pl.col("earnings_yield").is_not_null()).tail(1).collect()
    if latest_frame.is_empty():
        warnings.append("implied_erp_unavailable;pe_or_cn10y_missing")
        latest_frame = series.lazy().tail(1).collect()
    latest = latest_frame.row(0, named=True)
    as_of = latest.get("date")
    matched_cn = [point for point in cn_history.points if as_of is None or point.date <= as_of]
    cn_last = matched_cn[-1] if matched_cn else None
    implied = latest.get("implied_erp")
    if implied is None:
        warnings.append("implied_erp_unavailable")
    history: list[ImpliedERPPoint] | None = None
    if history_mode and start_date is not None:
        history_rows = (
            series.lazy()
            .filter((pl.col("date") >= start_date) & (pl.col("date") <= end))
            .collect()
            .iter_rows(named=True)
        )
        history = [
            ImpliedERPPoint(
                date=row["date"],
                pe_ttm=row["pe_ttm"],
                earnings_yield=row["earnings_yield"],
                cn10y=row["cn10y"],
                implied_erp=row["implied_erp"],
            )
            for row in history_rows
        ]
    latest_pe = latest.get("pe_ttm")
    earnings_yield = latest.get("earnings_yield")
    cn10y = latest.get("cn10y")
    spread = latest.get("spread_vs_configured")
    markdown = erp_presenter.render_implied_erp(
        index_code=index_code,
        as_of=as_of,
        num_history_points=len(history) if history is not None else 0,
        latest_pe=latest_pe,
        earnings_yield=earnings_yield,
        cn10y=cn10y,
        cn_date=cn_last.date if cn_last else None,
        implied=implied,
        configured_erp=_CHINA_ERP_DEFAULT,
        configured_as_of=_CHINA_ERP_AS_OF,
        spread=spread,
    )
    result = ImpliedERP(
        ok=implied is not None,
        index_code=index_code,
        index_name=None,
        as_of=as_of,
        pe_ttm=latest_pe,
        earnings_yield=earnings_yield,
        cn10y=cn10y,
        cn10y_date=cn_last.date if cn_last else None,
        implied_erp=implied,
        configured_erp=_CHINA_ERP_DEFAULT,
        configured_erp_as_of=_CHINA_ERP_AS_OF,
        spread_vs_configured=spread,
        warnings=warnings,
        history=history,
    )
    return build_view(ImpliedERPView, result, markdown=markdown)


async def compute_implied_erp(
    index_code: str = "000300",
    start_date: Date | None = None,
    end_date: Date | None = None,
) -> ImpliedERPView:
    now = get_now_cn()
    end = end_date or now.date()
    history_mode = start_date is not None
    inputs = await load_market_erp_inputs(index_code, start_date, end_date, now=now.date())
    return await asyncio.to_thread(
        _build_implied_erp_result,
        index_code,
        inputs,
        start_date=start_date,
        end=end,
        history_mode=history_mode,
    )


__all__ = [
    "compute_implied_erp",
    "estimate_beta_local",
    "get_ah_share_snapshot",
    "get_beta_history",
]
