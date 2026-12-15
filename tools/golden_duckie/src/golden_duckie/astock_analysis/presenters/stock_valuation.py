"""Markdown presenters for single-stock valuation models."""

from golden_duckie.astock_analysis.models import (
    CrossValidation,
    ImpliedExpectations,
    MarketCapVerification,
    ScenarioValuation,
    TerminalValue,
    ValuationRatiosVerification,
)
from golden_duckie.core.format import (
    format_code,
    format_grouped_number,
    format_multiple,
    format_percent,
    format_signed_percent,
)
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.core.rounding import round_to


def render_terminal_value(result: TerminalValue) -> str:
    builder = MarkdownBuilder().paragraph(
        f"终值 PE = (1 − g/ROIC) / (r − g)；币种：{result.currency}"
    )
    if result.price is not None:
        builder.paragraph(f"现价：{format_grouped_number(result.price, 4)} {result.currency}")
    upside_text = format_signed_percent(result.upside)
    value_per_share_text = format_grouped_number(result.value_per_share, 2)
    builder.table(
        ["参数", "数值"],
        [
            ["EPS", f"{format_grouped_number(result.eps, 4)} {result.currency}"],
            ["ROIC", format_percent(result.roic)],
            ["永续增速 g", format_percent(result.growth)],
            ["折现率 r", format_percent(result.discount_rate)],
            ["留存率 g/ROIC", format_percent(result.retention)],
            ["派息率 1−g/ROIC", format_percent(result.payout)],
            [
                "分母 r−g",
                format_percent(result.spread),
            ],
            [
                "终值 PE",
                format_grouped_number(round_to(result.pe, 2), 2) if result.pe is not None else "—",
            ],
            ["每股价值", f"{value_per_share_text} {result.currency}"],
            ["相对现价", upside_text],
        ],
        aligns=[None, "right"],
    )
    builder.paragraph("结论：" + result.message)
    return builder.render()


def render_implied_expectations(result: ImpliedExpectations) -> str:
    builder = MarkdownBuilder().paragraph(
        f"现价 {format_grouped_number(result.price, 4)} {result.currency}，"
        f"EPS {format_grouped_number(result.eps, 4)}；"
        f"折现率 r {format_percent(result.discount_rate)}，"
        f"ROIC {format_percent(result.roic)}，"
        f"{result.num_years} 年"
    )
    table_rows = [
        [
            "当前 PE",
            format_grouped_number(round_to(result.current_pe, 2), 2)
            if result.current_pe is not None
            else "—",
            "现价 / EPS",
        ],
        [
            "隐含永续增速 g",
            format_percent(result.implied_perpetual_growth),
            format_code(result.perpetual_growth_status),
        ],
    ]
    if result.implied_exit_pe is not None and result.explicit_growth is not None:
        table_rows.append(
            [
                "隐含退出 PE",
                format_grouped_number(round_to(result.implied_exit_pe, 2), 2),
                f"给定 EPS 年化 {format_percent(result.explicit_growth)}，{result.num_years} 年后",
            ]
        )
    if result.implied_eps_cagr is not None:
        given_exit_pe = format_grouped_number(
            round_to(result.given_exit_pe, 2) if result.given_exit_pe is not None else None, 2
        )
        table_rows.append(
            [
                "隐含 EPS 年化增速",
                format_percent(result.implied_eps_cagr),
                f"给定退出 PE {given_exit_pe}，{result.num_years} 年",
            ]
        )
    builder.table(["反推项", "结果", "说明"], table_rows, aligns=[None, "right", None])
    builder.paragraph("结论：" + result.message)
    return builder.render()


def render_market_cap_verification(result: MarketCapVerification) -> str:
    deviation_text = format_signed_percent(result.deviation)
    return (
        MarkdownBuilder()
        .table(
            ["项目", "数值"],
            [
                ["股价", f"{format_grouped_number(result.price, 4)} {result.currency}"],
                ["总股本", format_grouped_number(result.shares, 4)],
                [
                    "计算市值",
                    f"{format_grouped_number(result.calculated_market_cap)} {result.currency}",
                ],
                [
                    "报告市值",
                    f"{format_grouped_number(result.reported_market_cap)} {result.currency}",
                ],
                ["偏差", deviation_text],
                ["状态", format_code(result.status)],
                ["说明", result.message],
            ],
            aligns=[None, "right"],
        )
        .render()
    )


def render_valuation_ratios(result: ValuationRatiosVerification) -> str:
    rows = [
        ("PE (TTM)", format_multiple(result.pe_ttm)),
        ("盈利收益率", format_percent(result.earnings_yield)),
        ("PB", format_multiple(result.pb)),
        ("ROE", format_percent(result.roe)),
        ("P/FCF", format_multiple(result.p_fcf)),
        ("FCF 收益率", format_percent(result.fcf_yield)),
        ("股息率", format_percent(result.dividend_yield)),
    ]
    return (
        MarkdownBuilder()
        .paragraph(f"当前股价：{format_grouped_number(result.price, 4)}")
        .table(["指标", "数值"], [list(row) for row in rows], aligns=[None, "right"])
        .render()
    )


def render_cross_validation(result: CrossValidation) -> str:
    table_rows = [
        [
            format_code(row.source),
            format_grouped_number(row.value, 4),
            format_signed_percent(row.deviation),
            format_code(row.status),
        ]
        for row in result.checks
    ]
    conclusion = (
        "所有来源偏差 ≤ 容差" if result.all_consistent else "存在来源偏差 > 容差，需核实口径或原文"
    )
    return (
        MarkdownBuilder()
        .paragraph(
            f"字段：{format_code(result.field)}（单位：{result.unit or '—'}），"
            f"参考中位数：{format_grouped_number(result.consensus, 4)}"
        )
        .table(["来源", "数值", "偏差", "状态"], table_rows, aligns=[None, "right", "right", None])
        .paragraph(f"结论：{conclusion}")
        .render()
    )


def render_scenario_valuation(result: ScenarioValuation) -> str:
    scenario_rows = [
        [
            row.name,
            format_percent(row.growth),
            format_multiple(row.exit_pe),
            f"{row.target_eps:.4f}",
            f"{row.target_price:.4f}",
            format_signed_percent(row.upside),
        ]
        for row in result.scenarios
    ]
    return (
        MarkdownBuilder()
        .paragraph(
            f"当前股价：{format_grouped_number(result.price, 4)} {result.currency}；"
            f"当前 EPS：{format_grouped_number(result.eps, 4)}；预测期：{result.num_years} 年"
        )
        .table(
            ["情景", "年增速", "退出 PE", "目标 EPS", "目标价", "涨跌幅"],
            scenario_rows,
            aligns=[None, "right", "right", "right", "right", "right"],
        )
        .paragraph("所有计算使用浮点数并按固定小数位舍入输出，结果可复算。")
        .render()
    )


__all__ = [
    "render_cross_validation",
    "render_implied_expectations",
    "render_market_cap_verification",
    "render_scenario_valuation",
    "render_terminal_value",
    "render_valuation_ratios",
]
