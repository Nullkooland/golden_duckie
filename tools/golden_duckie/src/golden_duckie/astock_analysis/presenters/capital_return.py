"""Markdown presenters for NOPAT/ROIC, WACC and combined capital-return results."""

from golden_duckie.astock_analysis.models import (
    NOPAT_ROIC,
    WACC,
    CapitalReturn,
    CapitalReturnStatus,
)
from golden_duckie.core.format import format_code, format_money, format_percent
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.core.types import SecID


def render_roic_not_applicable(secid: SecID, name: str | None) -> str:
    return MarkdownBuilder().heading(f"{name or format_code(secid)} · NOPAT / ROIC").bullets(
        ["结论：金融企业不适用标准 NOPAT/ROIC；请使用 ROE/ROTE、CET1、RWA、NIM 等专用指标。"]
    ).render() + chr(10)


def render_roic_insufficient(secid: SecID, name: str | None, reason: str) -> str:
    return MarkdownBuilder().heading(f"{name or format_code(secid)} · NOPAT / ROIC").bullets(
        [f"数据不足：{reason}"]
    ).render() + chr(10)


def render_wacc_not_applicable(secid: SecID, name: str | None) -> str:
    return MarkdownBuilder().heading(f"{name or format_code(secid)} · WACC").bullets(
        ["结论：金融企业不适用标准 WACC；请使用股权成本/ROTE 与监管资本指标。"]
    ).render() + chr(10)


def render_wacc_insufficient(secid: SecID, name: str | None) -> str:
    return MarkdownBuilder().heading(f"{name or format_code(secid)} · WACC").bullets(
        ["数据不足：缺少市值、无风险利率或 beta，无法计算。"]
    ).render() + chr(10)


def render_nopat_roic(result: NOPAT_ROIC) -> str:
    if result.status is CapitalReturnStatus.NOT_APPLICABLE:
        return render_roic_not_applicable(result.secid, result.name)
    if result.status is CapitalReturnStatus.INSUFFICIENT_DATA:
        reason = result.warnings[0] if result.warnings else "insufficient_data"
        return render_roic_insufficient(result.secid, result.name, reason)
    builder = MarkdownBuilder().heading(
        f"{result.name or format_code(result.secid)} · NOPAT / ROIC"
    )
    builder.bullets(
        [
            f"secid：{format_code(result.secid)}；截至：{result.as_of}；行业：{result.industry}；"
            f"状态：{format_code(result.status)}",
            f"NOPAT 口径：{format_code(result.nopat_basis)}；"
            f"税率来源：{format_code(result.tax_rate_source)}",
        ]
    )
    builder.table(
        ["指标", "数值"],
        [
            ["EBIT（报告口径 TTM）", format_money(result.ebit_reported_ttm)],
            ["EBIT（核心口径 TTM）", format_money(result.ebit_core_ttm)],
            ["有效税率", format_percent(result.effective_tax_rate)],
            ["NOPAT TTM", format_money(result.nopat_ttm)],
            ["投入资本（期末）", format_money(result.invested_capital_end)],
            ["投入资本（平均）", format_money(result.invested_capital_avg)],
            ["ROIC TTM", format_percent(result.roic_ttm)],
            ["ROIC 最新年报", format_percent(result.roic_fy)],
            ["ROIC 正常化（近 5 年平均）", format_percent(result.roic_normalized)],
        ],
        aligns=[None, "right"],
    )
    if result.warning_details:
        builder.quote(
            "警告（分级）："
            + "；".join(
                f"[{item.severity}] {item.code}: {item.message}" for item in result.warning_details
            )
        )
    elif result.warnings:
        builder.quote("警告：" + "；".join(result.warnings))
    return builder.render() + chr(10)


def render_wacc(result: WACC) -> str:
    if result.status is CapitalReturnStatus.NOT_APPLICABLE:
        return render_wacc_not_applicable(result.secid, result.name)
    if result.status is CapitalReturnStatus.INSUFFICIENT_DATA:
        return render_wacc_insufficient(result.secid, result.name)
    builder = MarkdownBuilder().heading(f"{result.name or format_code(result.secid)} · WACC")
    builder.bullets(
        [
            f"secid：{format_code(result.secid)}；截至：{result.as_of}；行业：{result.industry}；"
            f"状态：{format_code(result.status)}",
            f"Beta：{result.beta}，来源 {format_code(result.beta_source.label)}；无风险利率："
            f"{format_percent(result.risk_free)}；ERP："
            f"{format_percent(result.equity_risk_premium)}",
        ]
    )
    builder.table(
        ["指标", "数值"],
        [
            ["股权成本", format_percent(result.cost_of_equity)],
            [
                f"债务成本，来源 {format_code(result.cost_of_debt_source)}",
                format_percent(result.cost_of_debt),
            ],
            ["有效税率", format_percent(result.effective_tax_rate)],
            ["股权市值", format_money(result.market_value_equity)],
            ["有息负债", format_money(result.interest_bearing_debt)],
            ["股权权重", format_percent(result.equity_weight)],
            ["债务权重", format_percent(result.debt_weight)],
            ["WACC", format_percent(result.wacc)],
        ],
        aligns=[None, "right"],
    )
    if result.warning_details:
        builder.quote(
            "警告（分级）："
            + "；".join(
                f"[{item.severity}] {item.code}: {item.message}" for item in result.warning_details
            )
        )
    elif result.warnings:
        builder.quote("警告：" + "；".join(result.warnings))
    return builder.render() + chr(10)


def render_capital_return(result: CapitalReturn) -> str:
    return (
        MarkdownBuilder()
        .heading(f"{result.name or format_code(result.secid)} · NOPAT / ROIC / WACC")
        .extend_markdown(render_nopat_roic(result.roic))
        .extend_markdown(render_wacc(result.wacc))
        .render()
    )


__all__ = [
    "render_capital_return",
    "render_nopat_roic",
    "render_roic_insufficient",
    "render_roic_not_applicable",
    "render_wacc",
    "render_wacc_insufficient",
    "render_wacc_not_applicable",
]
