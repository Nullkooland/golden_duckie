"""Markdown presenters for ledger results."""

from datetime import date as Date

from golden_duckie.core.format import (
    format_code,
    format_percent,
    format_signed_percent,
)
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.portfolio.models import (
    LedgerAppendSummary,
    LedgerBackup,
    LedgerReport,
    LedgerSnapshot,
    LedgerSnapshotData,
    LedgerSnapshotEmpty,
    LedgerTable,
    LedgerVerification,
    ReconciliationStatus,
)


def render_ledger_verification(result: LedgerVerification) -> str:
    checks_passed = not result.errors
    builder = MarkdownBuilder().heading("账本校验结果")
    builder.bullets(
        [
            f"交易记录：{result.num_transactions} 行",
            f"快照记录：{result.num_snapshots} 行",
            f"人工核对记录：{result.num_reconciliations} 行",
            ("结果：✅ 通过" if checks_passed else f"结果：❌ 发现 {len(result.errors)} 个错误"),
        ]
    )
    if result.errors:
        builder.bullets([f"❌ {error}" for error in result.errors])
    if result.warnings:
        builder.bullets([f"⚠️ {warning}" for warning in result.warnings])
    return builder.render()


def render_ledger_report(result: LedgerReport) -> str:
    builder = MarkdownBuilder().heading("账本历史报告")
    snapshots = result.snapshots
    if snapshots:
        builder.table(
            ["日期", "快照", "总市值", "总成本", "账面收益", "收益率"],
            [
                [
                    row.as_of.isoformat(),
                    format_code(row.snapshot_id),
                    f"{row.total_market_value:,.2f}",
                    f"{row.total_cost:,.2f}",
                    f"{row.pnl:,.2f}",
                    format_signed_percent(row.return_ratio),
                ]
                for row in snapshots
            ],
            aligns=[None, None, "right", "right", "right", "right"],
        )
    else:
        builder.paragraph("区间内暂无快照。")
    summary = result.summary
    builder.bullets(
        [
            f"已实现基线：{summary.baseline_realized:,.2f}",
            f"基线后分红：{summary.dividends:,.2f}",
            f"已实现合计：{summary.realized_total:,.2f}",
            f"未实现（最新快照账面收益）：{summary.unrealized:,.2f}",
            f"XIRR：{format_signed_percent(result.xirr)}",
        ]
    )
    if result.weight_drift:
        builder.heading("权重漂移（首末快照对比）", level=2)
        builder.table(
            ["类别", "标的", "首", "末", "变化"],
            [
                [
                    row.category,
                    row.name,
                    format_percent(row.first_weight),
                    format_percent(row.last_weight),
                    format_signed_percent(row.delta),
                ]
                for row in result.weight_drift[:15]
            ],
            aligns=[None, None, "right", "right", "right"],
        )
    return builder.render()


def render_ledger_snapshot(result: LedgerSnapshot) -> str:
    if isinstance(result.state, LedgerSnapshotEmpty):
        return MarkdownBuilder().paragraph("账本中暂无快照。").render()
    data = result.state
    if not isinstance(data, LedgerSnapshotData):
        return MarkdownBuilder().paragraph("账本中暂无快照。").render()
    table_rows = [
        [
            row.category,
            row.name,
            "—" if row.quantity is None else f"{row.quantity:.4f}",
            "—" if row.price is None else f"{row.price:.4f}",
            f"{row.market_value:,.2f}",
            f"{row.cost:,.2f}",
            format_percent(row.weight),
            "—" if row.price_date is None else row.price_date.isoformat(),
            format_code(row.price_source),
        ]
        for row in data.positions
    ]
    title = f"账本快照 {data.as_of.isoformat()} {format_code(data.snapshot_id)}"
    return (
        MarkdownBuilder()
        .heading(title)
        .table(
            ["类别", "标的", "数量", "价格", "市值", "成本", "权重", "价格日期", "来源"],
            table_rows,
            aligns=[None, None, "right", "right", "right", "right", "right", None, None],
        )
        .paragraph(
            f"总市值 **{data.total_market_value:,.2f}** ｜ "
            f"总成本 **{data.total_cost:,.2f}** ｜ "
            f"账面收益 **{data.pnl:,.2f}** ｜ 收益率 "
            f"**{format_signed_percent(data.return_ratio)}**"
        )
        .render()
    )


def render_ledger_backup(result: LedgerBackup) -> str:
    files = (
        ", ".join(format_code(path) for path in result.files) if result.files else "（账本为空）"
    )
    return (
        MarkdownBuilder()
        .paragraph(f"已备份 {len(result.files)} 个文件 → `{result.path}`")
        .paragraph(f"文件：{files}")
        .render()
    )


def render_ledger_append_summary(
    result: LedgerAppendSummary,
    *,
    snapshot_id: str | None = None,
    as_of: Date | None = None,
    total_market_value: float | None = None,
    source: str | None = None,
    status: ReconciliationStatus | None = None,
) -> str:
    if result.table is LedgerTable.TRANSACTIONS:
        return (
            MarkdownBuilder()
            .paragraph(f"已追加 {result.num_rows_added} 条交易事实 → `{result.path}`")
            .paragraph(f"账本当前共 {result.num_rows} 条交易。")
            .render()
        )
    if result.table is LedgerTable.SNAPSHOTS:
        amount = total_market_value if total_market_value is not None else 0.0
        date_text = as_of.isoformat() if as_of is not None else "—"
        return (
            MarkdownBuilder()
            .paragraph(
                f"已写入快照 {format_code(snapshot_id or '')}（{date_text}，"
                f"{result.num_rows_added} 行，总市值 {amount:,.2f} 元）→ `{result.path}`"
            )
            .render()
        )
    date_text = as_of.isoformat() if as_of is not None else "—"
    status_text = status.value if status is not None else ""
    return (
        MarkdownBuilder()
        .paragraph(
            f"已记录人工核对（{date_text}，"
            f"{format_code(source) if source is not None and source != '' else ''}，"
            f"{format_code(status_text) if status_text != '' else ''}）"
            f"→ {format_code(result.path)}"
        )
        .paragraph(f"账本当前共 {result.num_rows} 条人工核对记录。")
        .render()
    )
