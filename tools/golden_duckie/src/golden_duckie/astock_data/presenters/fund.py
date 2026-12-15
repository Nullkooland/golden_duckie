"""Presenter for fund-related data results."""

from golden_duckie.astock_data.models import ETFPremiumDiscountRecord, ETFPremiumDiscounts
from golden_duckie.core.format import format_code, format_number, format_signed_percent
from golden_duckie.core.markdown import MarkdownBuilder


def _premium_row_cells(row: ETFPremiumDiscountRecord) -> list[str]:
    return [
        format_code(row.fund_id) if row.fund_id is not None else "-",
        row.name or "-",
        row.index_name or "-",
        format_number(row.price, 3),
        format_signed_percent(row.change_ratio),
        format_number(row.fund_nav, 4),
        format_number(row.iopv, 4),
        format_signed_percent(row.premium_discount),
        format_code(row.premium_discount_source)
        if row.premium_discount_source is not None
        else "-",
    ]


def render_etf_premium_discounts(result: ETFPremiumDiscounts) -> str:
    builder = MarkdownBuilder().table(
        ["代码", "名称", "跟踪指数", "价格", "涨跌%", "净值", "IOPV", "溢价/折价%", "来源"],
        [_premium_row_cells(row) for row in result.funds],
        aligns=[None, None, None, "right", "right", "right", "right", "right", None],
    )
    if result.note != "":
        builder.quote(result.note)
    return builder.render()


__all__ = ["render_etf_premium_discounts"]
