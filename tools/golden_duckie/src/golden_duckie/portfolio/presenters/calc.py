"""Markdown presenters for portfolio calculations."""

from golden_duckie.core.format import (
    format_grouped_number,
    format_percent,
    format_signed_percent,
    format_unit_price,
)
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.core.rounding import round_money, round_percent
from golden_duckie.portfolio.models import (
    AssetKind,
    CashflowPlan,
    GlidePath,
    MADeviation,
    MigrationPlan,
    PortfolioValuation,
    RebalancePlan,
    TriggerCheck,
)

_KIND_LABELS = {
    AssetKind.STOCK: "股票",
    AssetKind.FUND: "基金",
    AssetKind.GOLD: "黄金",
    AssetKind.BOND: "债券",
    AssetKind.CASH: "现金",
    AssetKind.OTHER: "其他",
}


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def render_portfolio_valuation(result: PortfolioValuation) -> str:
    table_rows = [
        [
            row.name,
            _KIND_LABELS.get(row.kind, "其他"),
            format_grouped_number(row.quantity),
            format_unit_price(row.price),
            format_unit_price(row.cost_per_unit),
            format_grouped_number(row.market_value),
            format_grouped_number(row.cost),
            format_grouped_number(row.pnl),
            format_signed_percent(row.return_ratio),
            format_percent(row.weight),
        ]
        for row in result.positions
    ]
    totals = result.totals
    table_rows.append(
        [
            "**合计**",
            "—",
            "—",
            "—",
            "—",
            f"**{format_grouped_number(totals.market_value)}**",
            f"**{format_grouped_number(totals.cost)}**",
            f"**{format_grouped_number(totals.pnl)}**",
            f"**{format_signed_percent(totals.return_ratio)}**",
            "**100.00%**",
        ]
    )
    return (
        MarkdownBuilder()
        .table(
            ["标的", "类别", "数量", "价格", "成本/单位", "市值", "成本", "收益", "收益率", "权重"],
            table_rows,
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
            ],
        )
        .render()
    )


def render_ma_deviation(result: MADeviation) -> str:
    table_rows = [
        [
            item.name,
            row.timestamp.isoformat(),
            format_grouped_number(row.close),
            format_grouped_number(row.ma),
            format_signed_percent(row.deviation),
        ]
        for item in result.series
        for row in item.points
    ]
    return (
        MarkdownBuilder()
        .table(
            ["指数", "日期", "收盘", f"MA{result.window}", "偏离"],
            table_rows,
            aligns=[None, None, "right", "right", "right"],
        )
        .render()
    )


def render_glide_path(result: GlidePath) -> str:
    names = [cell.name for cell in result.schedule[0].classes] if result.schedule else []
    headers = ["时点", "总资产", *names]
    table_rows = [
        [
            "现在" if row.month == 0 else f"{row.month} 个月",
            format_grouped_number(row.total),
            *(format_percent(cell.weight) for cell in row.classes),
        ]
        for row in result.schedule
    ]
    return (
        MarkdownBuilder()
        .table(headers, table_rows, aligns=[None, "right", *("right" for _ in names)])
        .render()
    )


def render_rebalance_plan(result: RebalancePlan) -> str:
    table_rows = [
        [
            row.name,
            format_grouped_number(row.current_value),
            format_percent(row.current_weight),
            format_percent(row.target_weight),
            format_signed_percent(row.drift),
            format_grouped_number(row.target_value),
            format_grouped_number(row.trade_amount),
            "触发" if row.outside_band else "区间内",
        ]
        for row in result.positions
    ]
    return (
        MarkdownBuilder()
        .table(
            ["类别", "当前市值", "当前权重", "目标权重", "偏离", "目标市值", "调整", "状态"],
            table_rows,
            aligns=[None, "right", "right", "right", "right", "right", "right", None],
        )
        .render()
    )


def render_cashflow_plan(result: CashflowPlan) -> str:
    table_rows = [
        [
            row.name,
            format_grouped_number(row.amount),
            format_grouped_number(row.annual),
            format_percent(row.share),
            row.note + ("（补足）" if row.balancing else ""),
        ]
        for row in result.buckets
    ]
    allocated_share = round_percent(_ratio(result.allocated, result.surplus))
    table_rows.append(
        [
            "**合计**",
            f"**{format_grouped_number(round_money(result.allocated))}**",
            f"**{format_grouped_number(round_money(result.allocated * 12))}**",
            f"**{format_percent(allocated_share)}**",
            "—",
        ]
    )
    return (
        MarkdownBuilder()
        .table(
            ["用途", "每月", "年化", "占结余", "说明"],
            table_rows,
            aligns=[None, "right", "right", "right", None],
        )
        .render()
    )


def render_trigger_check(result: TriggerCheck) -> str:
    table_rows = [
        [
            row.name,
            format_grouped_number(row.value),
            format_grouped_number(row.level),
            row.operator.value,
            format_signed_percent(row.distance),
            "已触发" if row.triggered else "未触发",
            row.action,
        ]
        for row in result.checks
    ]
    return (
        MarkdownBuilder()
        .table(
            ["触发项", "现值", "阈值", "条件", "距阈值", "状态", "动作"],
            table_rows,
            aligns=[None, "right", "right", None, "right", None, None],
        )
        .render()
    )


def render_migration_plan(result: MigrationPlan) -> str:
    names = [cell.name for cell in result.batches[0].allocations] if result.batches else []
    headers = ["批次", "日期", *names, "合计卖出", "剩余"]
    table_rows = [
        [
            f"第 {batch.batch} 批",
            batch.date.isoformat() if batch.date is not None else "—",
            *(format_grouped_number(cell.sell_amount) for cell in batch.allocations),
            format_grouped_number(batch.total_sell),
            format_grouped_number(batch.total_remaining),
        ]
        for batch in result.batches
    ]
    return (
        MarkdownBuilder()
        .table(
            headers,
            table_rows,
            aligns=[None, None, *("right" for _ in names), "right", "right"],
        )
        .render()
    )
