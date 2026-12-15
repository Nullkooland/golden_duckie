"""Presenter for treasury-yield data results."""

from golden_duckie.astock_data.models import TreasuryYieldHistory
from golden_duckie.core.format import format_code, format_percent
from golden_duckie.core.markdown import MarkdownBuilder


def render_treasury_yield_history(result: TreasuryYieldHistory) -> str:
    first = result.points[0] if result.points else None
    last = result.points[-1] if result.points else None
    return (
        MarkdownBuilder()
        .heading("中国 10Y 国债收益率历史")
        .bullets(
            [
                f"来源：{format_code(result.source)}；区间：{first.date if first else '—'} → "
                f"{last.date if last else '—'}；观测数：{result.num_points}",
                f"最新 10Y：{format_percent(last.y10) if last else '—'}",
            ]
        )
        .render()
    )


__all__ = ["render_treasury_yield_history"]
