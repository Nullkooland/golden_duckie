"""Markdown presenters for capital-sensitivity results."""

from golden_duckie.astock_analysis.models import CapitalSensitivity
from golden_duckie.core.format import format_code, format_percent, format_signed_percent
from golden_duckie.core.markdown import MarkdownBuilder


def render_capital_sensitivity(data: CapitalSensitivity) -> str:
    builder = MarkdownBuilder().heading(
        f"{data.name or format_code(data.secid)} · ROIC / WACC 敏感性"
    )
    bullets = [
        f"secid：{format_code(data.secid)}；截至：{data.as_of}；行业：{data.industry}；"
        f"状态：{format_code(data.status)}",
        f"ROIC：TTM {format_percent(data.roic_ttm)}；最新年报 "
        f"{format_percent(data.roic_fy)}；"
        f"5 年正常化 {format_percent(data.roic_normalized)}",
    ]
    if data.baseline_wacc is not None:
        baseline_line = (
            f"基线：WACC {format_percent(data.baseline_wacc)}；股权成本 "
            f"{format_percent(data.baseline_cost_of_equity)}；ROIC TTM−WACC "
            f"{format_signed_percent(data.baseline_roic_wacc_ttm)}"
        )
        if data.wacc_min is not None and data.wacc_max is not None:
            baseline_line += (
                f"；情景 WACC 区间 {format_percent(data.wacc_min)}–"
                f"{format_percent(data.wacc_max)}"
                f"（幅度 {format_percent(round(data.wacc_max - data.wacc_min, 2))}）"
            )
        bullets.append(baseline_line)
    builder.bullets(bullets)
    builder.table(
        [
            "驱动",
            "情景",
            "Beta",
            "ERP",
            "Rf",
            "Rd",
            "股权成本",
            "WACC",
            "ROIC TTM−WACC",
            "年报−WACC",
            "正常化−WACC",
        ],
        [
            [
                row.driver,
                row.scenario,
                f"{row.beta:.3f}",
                format_percent(row.erp),
                format_percent(row.risk_free),
                format_percent(row.cost_of_debt),
                format_percent(row.cost_of_equity),
                format_percent(row.wacc),
                format_signed_percent(row.roic_wacc_ttm),
                format_signed_percent(row.roic_wacc_fy),
                format_signed_percent(row.roic_wacc_normalized),
            ]
            for row in data.scenarios
        ],
        aligns=[
            None,
            None,
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
            "right",
        ],
    )
    builder.quote(
        "注：敏感性只调整折现率输入，ROIC 保持当前口径；用于估值压力测试/背景校验，"
        "不构成交易触发或仓位调整依据。"
    )
    if data.warnings:
        builder.quote("警告：" + "；".join(data.warnings))
    return builder.render() + chr(10)


__all__ = ["render_capital_sensitivity"]
