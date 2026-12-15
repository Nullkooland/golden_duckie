"""Markdown presenter for earnings-season report reviews."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date as Date
from datetime import datetime as DateTime
from typing import TYPE_CHECKING

from golden_duckie.astock_analysis import financial_review as review_core
from golden_duckie.astock_analysis.models import (
    CheckStatus,
    FinancialReview,
    FinancialReviewBatchItem,
    FinancialReviewBatchSuccess,
    FinancialReviewStatus,
    ReviewCategory,
    ReviewFinding,
)
from golden_duckie.astock_data.models import FinancialReport
from golden_duckie.core.format import (
    format_code,
    format_money,
    format_percent,
    format_ratio,
    format_signed_percent,
)
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.core.parse import CN_TZ

if TYPE_CHECKING:
    from golden_duckie.astock_analysis.financial_review import (
        _DisciplineOutcome,
        _ReviewContext,
    )

WARN = CheckStatus.WARN
FAIL = CheckStatus.FAIL
_STATUS_ICON: dict[CheckStatus, str] = {
    CheckStatus.PASS: "✅",
    CheckStatus.WARN: "⚠️",
    CheckStatus.FAIL: "❌",
    CheckStatus.INFO: "ℹ️",
    CheckStatus.NA: "➖",
}
_CONSISTENCY = ReviewCategory.CONSISTENCY
_DISCIPLINE = ReviewCategory.DISCIPLINE
_ANOMALY = ReviewCategory.ANOMALY


def build_batch_markdown(items: Sequence[FinancialReviewBatchItem]) -> str:
    """Build a compact batch summary table for financial reviews."""
    num_items_total = len(items)
    num_items_succeeded = sum(1 for item in items if isinstance(item, FinancialReviewBatchSuccess))
    num_items_failed = num_items_total - num_items_succeeded
    rows: list[list[str]] = []
    for item in items:
        if isinstance(item, FinancialReviewBatchSuccess):
            review = item.review
            warnings = ", ".join(format_code(code) for code in review.warning_finding_codes) or "—"
            period_label = review.period.label if review.period is not None else "—"
            rows.append(
                [
                    format_code(item.secid),
                    review.name or "—",
                    period_label,
                    format_code(review.status.value),
                    warnings,
                    "—",
                ]
            )
        else:
            rows.append(
                [
                    format_code(item.secid),
                    "—",
                    "—",
                    format_code("failed"),
                    "—",
                    item.error if item.error else "unknown error",
                ]
            )
    return MarkdownBuilder().heading("批量财报审阅").bullets(
        [f"合计：{num_items_total}；成功：{num_items_succeeded}；失败：{num_items_failed}"]
    ).table(["代码", "名称", "报告期", "状态", "警告项", "错误"], rows).render() + chr(10)


def render_empty_review(financial: FinancialReport) -> str:
    return (
        MarkdownBuilder()
        .heading(f"财报审阅：{financial.name or format_code(financial.secid)}")
        .paragraph("无可用财报数据。")
        .render()
    )


def render_review(review: FinancialReview, financial: FinancialReport) -> str:
    """Render a pure FinancialReview result with its report context."""
    if review.status is FinancialReviewStatus.NO_DATA:
        return render_empty_review(financial)
    if review.period is None:
        return render_empty_review(financial)
    summary_rows = [row for row in financial.summary if row.period is not None]
    summary_rows.sort(
        key=lambda row: (row.report_date or Date.min, row.period.label if row.period else ""),
        reverse=True,
    )
    latest_summary = review_core._find_period_row(summary_rows, review.period)
    if latest_summary is None:
        return render_empty_review(financial)
    ctx = review_core._build_context(financial, latest_summary, summary_rows)
    discipline = review_core._check_discipline(ctx)
    trend_rows = review_core._recent_trend_rows(ctx)
    return render_financial_review(ctx, review.findings, trend_rows, discipline)


def render_financial_review(
    ctx: _ReviewContext,
    findings: list[ReviewFinding],
    trend_rows: list[
        tuple[str, float | None, float | None, float | None, float | None, float | None]
    ],
    outcome: _DisciplineOutcome,
) -> str:
    financial = ctx.financial
    latest_summary = ctx.latest_summary
    period = ctx.period
    revenue = ctx.revenue
    net_profit = ctx.net_profit
    revenue_yoy = ctx.revenue_yoy
    net_profit_yoy = ctx.net_profit_yoy
    deducted_net_profit = ctx.deducted_net_profit
    deducted_net_profit_yoy = ctx.deducted_net_profit_yoy
    gross_margin = ctx.gross_margin
    operating_cashflow = ctx.operating_cashflow
    operating_cashflow_yoy = ctx.operating_cashflow_yoy
    accounts_receivable = ctx.accounts_receivable
    accounts_receivable_yoy = ctx.accounts_receivable_yoy
    inventory = ctx.inventory
    inventory_yoy = ctx.inventory_yoy
    debt_ratio = ctx.debt_ratio
    current_ratio = ctx.current_ratio
    industry = ctx.industry
    operating_cashflow_to_net_profit_ratio = outcome.operating_cashflow_to_net_profit_ratio
    non_recurring_ratio = outcome.non_recurring_ratio
    collection = outcome.collection
    assert period is not None
    # ---- markdown ---------------------------------------------------------- #
    non_recurring_text = format_percent(non_recurring_ratio)
    title = f"{financial.name} " if financial.name is not None and financial.name != "" else ""
    builder = MarkdownBuilder().heading(
        f"财报审阅：{title}{format_code(financial.secid)} {period.label}"
    )
    builder.paragraph(
        f"报告期：{period.label} ｜ 披露日：{latest_summary.notice_date or '—'} ｜ "
        f"类型：{industry.value if industry is not None else '—'} ｜ "
        f"数据口径：{period.label} 累计（YTD，未年化）"
    )
    builder.heading("核心数据（YTD 累计，同比）", level=2)
    builder.table(
        ["指标", "数值", "同比"],
        [
            ["营业收入", format_money(revenue), format_signed_percent(revenue_yoy)],
            ["归母净利", format_money(net_profit), format_signed_percent(net_profit_yoy)],
            [
                "扣非净利",
                format_money(deducted_net_profit),
                format_signed_percent(deducted_net_profit_yoy),
            ],
            ["非经常性损益占比", non_recurring_text, "—"],
            ["毛利率", format_percent(gross_margin), "—"],
            ["ROE（未年化）", format_percent(latest_summary.roe), "—"],
            [
                "经营现金流",
                format_money(operating_cashflow),
                format_signed_percent(operating_cashflow_yoy),
            ],
            ["经营现金流 / 归母净利", format_ratio(operating_cashflow_to_net_profit_ratio), "—"],
            ["收现比", format_ratio(collection), "—"],
            [
                "应收 / 存货",
                f"{format_money(accounts_receivable)} / {format_money(inventory)}",
                f"{format_signed_percent(accounts_receivable_yoy)} / "
                f"{format_signed_percent(inventory_yoy)}",
            ],
            [
                "负债率 / 流动比率",
                f"{format_percent(debt_ratio)} / {format_percent(current_ratio)}",
                "—",
            ],
        ],
        aligns=[None, "right", "right"],
    )
    builder.heading("近 5 期趋势", level=2)
    builder.table(
        ["报告期", "营收同比", "归母同比", "毛利率", "ROE", "经营现金流/净利"],
        [
            [
                trend_period,
                format_signed_percent(trend_revenue_yoy),
                format_signed_percent(trend_net_profit_yoy),
                format_percent(trend_gross_margin),
                format_percent(trend_roe),
                format_ratio(trend_operating_cashflow_ratio),
            ]
            for (
                trend_period,
                trend_revenue_yoy,
                trend_net_profit_yoy,
                trend_gross_margin,
                trend_roe,
                trend_operating_cashflow_ratio,
            ) in trend_rows
        ],
        aligns=[None, "right", "right", "right", "right", "right"],
    )

    def render(category: ReviewCategory, title: str) -> None:
        items = [finding for finding in findings if finding.category == category]
        if not items:
            return
        builder.heading(title, level=2)
        builder.bullets(
            [
                f"{_STATUS_ICON.get(finding.status, finding.status)} "
                f"**{finding.label}**：{finding.detail}"
                for finding in items
            ]
        )

    render(_CONSISTENCY, "数据勾稽")
    render(_DISCIPLINE, "纪律检查")
    render(_ANOMALY, "异动提示")

    if not any(finding.category == _ANOMALY for finding in findings):
        builder.heading("异动提示", level=2)
        builder.bullets(["无"])

    builder.heading("下一步", level=2)
    builder.bullets(
        [
            "对照论文卡核心假设与红线，把【事实】证据写入追踪记录；",
            "数字引用以本页为准，不手算；异常项需结论时先回源核实公告。",
        ]
    )
    builder.heading("追踪记录草稿（供追加，不自动改文档）", level=2)
    warn_items = [finding for finding in findings if finding.status in (WARN, FAIL)]
    warn_text = (
        "；".join(f"{finding.label}：{finding.detail}" for finding in warn_items[:6])
        if warn_items
        else "无重大异动"
    )
    builder.quote(
        f"{DateTime.now(CN_TZ).date()} 财报审阅（{period.label}）："
        f"营收 {format_money(revenue)}"
        f"（同比 {format_signed_percent(revenue_yoy)}）、归母 {format_money(net_profit)}"
        f"（同比 {format_signed_percent(net_profit_yoy)}）、"
        f"毛利率 {format_percent(gross_margin)}；"
        f"提示：{warn_text}。"
    )
    return builder.render()
