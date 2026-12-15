"""Markdown presenters for ledger baseline results."""

from golden_duckie.core.format import format_code
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.portfolio.models import LedgerBaseline


def render_ledger_baseline(result: LedgerBaseline) -> str:
    return (
        MarkdownBuilder()
        .heading(f"账本基线 {result.as_of.isoformat()} {format_code(result.snapshot_id)}")
        .bullets(
            [
                f"开账事实（opening/已实现基线）：{result.num_transactions_added} 条",
                f"快照行：{result.num_rows_snapshot} 行",
                f"总市值：{result.total_market_value:,.2f} ｜ 总成本：{result.total_cost:,.2f}",
                f"累计已实现盈亏基线：{result.realized_pnl:,.2f}",
            ]
        )
        .render()
    )
