"""Markdown presenter for market-implied ERP."""

from datetime import date as Date

from golden_duckie.core.format import format_code, format_percent, format_signed_percent
from golden_duckie.core.markdown import MarkdownBuilder


def render_implied_erp(
    *,
    index_code: str,
    as_of: Date | None,
    num_history_points: int,
    latest_pe: float | None,
    earnings_yield: float | None,
    cn10y: float | None,
    cn_date: Date | None,
    implied: float | None,
    configured_erp: float,
    configured_as_of: Date,
    spread: float | None,
) -> str:
    return (
        MarkdownBuilder()
        .heading(f"{format_code(index_code)} · 市场隐含 ERP 参考")
        .bullets(
            [
                f"口径：盈利收益率（1 / PE_TTM）− 中国 10Y 国债收益率；"
                f"截至 {as_of}；历史观测 {num_history_points}",
                f"PE(TTM)：{latest_pe}；盈利收益率：{format_percent(earnings_yield)}",
                f"中国 10Y 国债：{format_percent(cn10y)}（{cn_date if cn_date else '—'}）",
                f"隐含 ERP 参考：{format_percent(implied)}",
                f"配置基线 ERP：{format_percent(configured_erp)}"
                f"（as_of={configured_as_of.isoformat()}）；"
                f"隐含 − 配置：{format_signed_percent(spread)}",
                "说明：盈利收益率减无风险利率是市场隐含 ERP 的简化代理，"
                "受指数 PE 会计口径、盈利周期与指数成分变化影响，仅作交叉校验，"
                "不自动替换 WACC 的配置 ERP。",
            ]
        )
        .render()
    )
