"""Markdown presenter for A/H share snapshots."""

from golden_duckie.astock_data.models import MarketQuote
from golden_duckie.core.format import (
    format_code,
    format_money,
    format_shares,
    format_signed_percent,
    format_text,
)
from golden_duckie.core.markdown import MarkdownBuilder
from golden_duckie.core.types import SecID


def render_ah_share_snapshot(
    *,
    secid: SecID,
    hk_secid: SecID,
    is_ah_tagged: bool,
    a_quote: MarketQuote,
    h_quote: MarketQuote,
    fx_rate: float | None,
    a_shares: float | None,
    h_shares: float | None,
    ratio: float | None,
    h_price_cny: float | None,
    premium: float | None,
    a_cap_cny: float | None,
    h_cap_cny: float | None,
    combined_cap_cny: float | None,
    note: str,
) -> str:
    return (
        MarkdownBuilder()
        .heading(f"{a_quote.name or h_quote.name or format_code(secid)} · A/H 报价参考")
        .table(
            ["市场", "secid", "价格", "涨跌", "PE(TTM)", "PB", "市值"],
            [
                [
                    "A 股",
                    format_code(secid),
                    f"{format_text(a_quote.price)} CNY",
                    f"{format_signed_percent(a_quote.change_ratio)}",
                    format_text(a_quote.pe_ttm),
                    format_text(a_quote.pb),
                    a_quote.total_market_cap_text,
                ],
                [
                    "H 股",
                    format_code(hk_secid),
                    f"{format_text(h_quote.price)} HKD",
                    f"{format_signed_percent(h_quote.change_ratio)}",
                    format_text(h_quote.pe_ttm),
                    format_text(h_quote.pb),
                    h_quote.total_market_cap_text,
                ],
            ],
            aligns=[None, None, "right", "right", "right", "right", "right"],
        )
        .bullets(
            [
                f"A+H 双上市：{'是' if is_ah_tagged else '否'}；"
                f"原始 A/H 价格比：{format_text(ratio)}",
                f"HKD/CNY：{format_text(fx_rate)}；A/H 溢价：{format_signed_percent(premium)}",
                f"股本拆分：A {format_shares(a_shares)} / H {format_shares(h_shares)}；"
                f"A 市值 {format_money(a_cap_cny)} / H 市值 {format_money(h_cap_cny)} /"
                f"合计 {format_money(combined_cap_cny)}",
                note,
            ]
        )
        .render()
    )
