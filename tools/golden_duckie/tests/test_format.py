"""Formatting helpers for Markdown-facing output."""

from datetime import date

from golden_duckie.core.format import (
    _MISSING_PLACEHOLDER,
    format_code,
    format_grouped_number,
    format_money,
    format_multiple,
    format_number,
    format_percent,
    format_ratio,
    format_shares,
    format_signed_percent,
    format_text,
    format_unit_price,
)


def test_format_code_wraps_identifiers_in_backticks() -> None:
    assert format_code("0.000807") == "`0.000807`"
    assert format_code("market_get_kline") == "`market_get_kline`"
    assert format_code(None) == _MISSING_PLACEHOLDER


def test_format_money_uses_commas_and_unit_spacing() -> None:
    assert format_money(5_000) == "5,000.00 元"
    assert format_money(50_000) == "5.00 万元"
    assert format_money(123_456_789) == "1.23 亿元"
    assert format_money(None) == _MISSING_PLACEHOLDER


def test_format_helpers_share_missing_placeholder() -> None:
    formatters = [
        format_code,
        format_money,
        format_shares,
        format_text,
        format_number,
        format_grouped_number,
        format_percent,
        format_signed_percent,
        format_ratio,
        format_multiple,
        format_unit_price,
    ]
    for formatter in formatters:
        assert formatter(None) == _MISSING_PLACEHOLDER


def test_format_multiple_appends_x() -> None:
    assert format_multiple(12.345) == "12.35 倍"
    assert format_multiple(8.0, 0) == "8 倍"


def test_format_text_renders_dates_iso_and_falls_back_to_str() -> None:
    assert format_text(date(2026, 12, 29)) == "2026-12-29"
    assert format_text(7.5) == "7.5"


def test_format_percent_and_signed_percent_use_decimal_ratios() -> None:
    assert format_percent(0.234) == "23.40%"
    assert format_percent(0.23456, 1) == "23.5%"
    assert format_signed_percent(1.23e-2) == "+1.23%"
    assert format_signed_percent(-1.23e-2) == "-1.23%"
