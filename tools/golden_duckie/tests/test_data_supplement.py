"""Balance-sheet detail (ROIC inputs) and China treasury yield."""

import asyncio
from datetime import date as Date
from typing import Any

import pytest

from golden_duckie.astock_data.models import (
    BalanceSheetDetailRow,
    FinancialIndicatorRow,
    FiscalQuarter,
)
from golden_duckie.astock_data.sources import east_money
from golden_duckie.core.types import MarketType, SecID

BALANCE_DETAIL_ROW = {
    "SECUCODE": "601899.SH",
    "SECURITY_CODE": "601899",
    "SECURITY_NAME_ABBR": "紫金矿业",
    "REPORT_DATE": "2026-09-30 00:00:00",
    "NOTICE_DATE": "2026-10-24 00:00:00",
    "SHORT_LOAN": 35_207_599_259.0,
    "SHORT_BOND_PAYABLE": None,
    "NONCURRENT_LIAB_1YEAR": 27_941_847_860.0,
    "LONG_LOAN": 41_904_209_712.0,
    "BOND_PAYABLE": 64_633_685_387.0,
    "LEASE_LIAB": 222_222_739.0,
    "MONETARYFUNDS": 90_391_714_028.0,
    "TOTAL_ASSETS": 559_336_374_506.0,
    "TOTAL_LIABILITIES": 279_131_853_955.0,
    "TOTAL_EQUITY": 280_204_520_551.0,
    "TOTAL_PARENT_EQUITY": 212_473_843_949.0,
    "MINORITY_EQUITY": 67_730_676_602.0,
    "SHARE_CAPITAL": 2_659_079_824.0,
    "TREASURY_SHARES": 3_434_374_064.0,
}


def test_balance_detail_row_sums_debt_and_net_debt() -> None:
    row = east_money.financials._balance_detail_row(BALANCE_DETAIL_ROW)
    assert isinstance(row, BalanceSheetDetailRow)
    assert row.period == FiscalQuarter(2026, 3)
    assert row.report_date == Date(2026, 9, 30)
    expected_debt = (
        35_207_599_259.0 + 27_941_847_860.0 + 41_904_209_712.0 + 64_633_685_387.0 + 222_222_739.0
    )
    assert row.interest_bearing_debt == expected_debt
    assert row.interest_bearing_debt_text == "1,699.10 亿元"
    assert row.cash == 90_391_714_028.0
    assert row.net_debt == expected_debt - 90_391_714_028.0
    assert row.parent_equity == 212_473_843_949.0
    assert row.minority_equity == 67_730_676_602.0
    assert row.share_capital == 2_659_079_824.0
    assert row.treasury_shares == 3_434_374_064.0
    assert row.total_current_assets is None


def test_balance_detail_row_maps_current_items() -> None:
    row = east_money.financials._balance_detail_row(
        {
            "REPORT_DATE": "2026-09-30 00:00:00",
            "TOTAL_CURRENT_ASSETS": 100.0,
            "TOTAL_CURRENT_LIAB": 60.0,
            "CONTRACT_ASSET": 10.0,
            "CONTRACT_LIAB": 8.0,
            "TRADE_FINASSET": 5.0,
            "OTHER_CURRENT_ASSET": 4.0,
            "OTHER_NONCURRENT_FINASSET": 3.0,
            "CIP": 2.0,
            "INTANGIBLE_ASSET": 1.0,
            "GOODWILL": 0.5,
            "DEFER_TAX_ASSET": 0.4,
            "DEFER_TAX_LIAB": 0.3,
            "USERIGHT_ASSET": 0.2,
            "MONETARYFUNDS": 20.0,
            "TOTAL_EQUITY": 50.0,
            "SHORT_LOAN": 10.0,
        }
    )
    assert row.total_current_assets == 100.0
    assert row.total_current_liab == 60.0
    assert row.contract_asset == 10.0
    assert row.contract_liab == 8.0
    assert row.trade_finasset == 5.0
    assert row.other_current_asset == 4.0
    assert row.other_noncurrent_finasset == 3.0
    assert row.cip == 2.0
    assert row.intangible_asset == 1.0
    assert row.goodwill == 0.5
    assert row.defer_tax_asset == 0.4
    assert row.defer_tax_liab == 0.3
    assert row.right_of_use_asset == 0.2
    assert row.interest_bearing_debt == 10.0
    assert row.net_debt == -10.0


def test_balance_detail_row_missing_debt_is_none() -> None:
    row = east_money.financials._balance_detail_row(
        {"REPORT_DATE": "2026-06-30 00:00:00", "MONETARYFUNDS": 100.0}
    )
    assert row.interest_bearing_debt is None
    assert row.net_debt is None
    assert row.cash == 100.0


def test_fetch_balance_detail_uses_f10_report(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, object] = {}

    async def fake_datacenter(report: str, **kwargs: object) -> list[dict[str, Any]]:
        calls["report"] = report
        calls["kwargs"] = kwargs
        return [BALANCE_DETAIL_ROW]

    monkeypatch.setattr(east_money.transport, "_get_datacenter", fake_datacenter)
    result = asyncio.run(east_money.fetch_balance_detail(SecID(MarketType.SH, "601899"), periods=4))
    assert calls["report"] == east_money.REPORT_BALANCE_DETAIL
    assert calls["report"] == "RPT_F10_FINANCE_GBALANCE"
    assert result.ok is True
    assert result.secid == SecID(MarketType.SH, "601899")
    assert result.name == "紫金矿业"
    assert result.num_rows == 1
    assert result.rows[0].period == FiscalQuarter(2026, 3)
    assert result.has_more is False


def test_fetch_balance_detail_falls_back_for_banks(monkeypatch: pytest.MonkeyPatch) -> None:
    tried: list[str] = []

    async def fake_datacenter(report: str, **_kwargs: object) -> list[dict[str, Any]]:
        tried.append(report)
        if report == "RPT_F10_FINANCE_GBALANCE":
            return []
        return [BALANCE_DETAIL_ROW]

    monkeypatch.setattr(east_money.transport, "_get_datacenter", fake_datacenter)
    result = asyncio.run(east_money.fetch_balance_detail(SecID(MarketType.SH, "600919"), periods=4))
    assert tried == ["RPT_F10_FINANCE_GBALANCE", "RPT_F10_FINANCE_BBALANCE"]
    assert result.ok is True
    assert result.rows[0].period == FiscalQuarter(2026, 3)


def test_fetch_financial_indicators(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_datacenter(report: str, **kwargs: object) -> list[dict[str, Any]]:
        assert report == east_money.REPORT_FINANCIAL_INDICATORS
        assert kwargs["columns"] == "ALL"
        return [
            {
                "SECURITY_NAME_ABBR": "中国移动",
                "REPORT_DATE": "2026-09-30 00:00:00",
                "NOTICE_DATE": "2026-10-21 00:00:00",
                "ROIC": 7.477,
                "ROICTZ": -10.67,
                "TAXRATE": 20.34,
                "PER_EBIT": 6.4168,
                "RDEXPEND": None,
                "TOTAL_SHARE": 21_707_718_514.0,
                "ROEJQ": 7.5,
                "XSMLL": 29.1,
                "XSJLL": 13.63,
                "INTSTCOVRATE": 53.38,
                "FCFF_FORWARD": 1.0,
                "FCFF_BACK": 0.9,
            }
        ]

    monkeypatch.setattr(east_money.transport, "_get_datacenter", fake_datacenter)
    result = asyncio.run(
        east_money.fetch_financial_indicators(SecID(MarketType.SH, "600941"), periods=4)
    )
    assert result.ok is True
    assert result.name == "中国移动"
    assert result.num_rows == 1
    row = result.rows[0]
    assert isinstance(row, FinancialIndicatorRow)
    assert row.period == FiscalQuarter(2026, 3)
    assert row.report_date == Date(2026, 9, 30)
    assert row.roic == 7.48e-2
    assert row.tax_rate == 0.2034
    assert row.total_share == 21_707_718_514.0
    assert row.rd_expend is None


def test_cn_treasury_yield_curve(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        {"SOLAR_DATE": "2026-12-21 00:00:00", "EMG00001310": None, "EMM00166466": None},
        {
            "SOLAR_DATE": "2026-12-18 00:00:00",
            "EMM00588704": 1.0962,
            "EMM00166462": 1.276,
            "EMM00166466": 1.515,
            "EMM00166469": 1.9701,
            "EMM01276014": 0.4188,
            "EMG00001310": 4.81,
        },
    ]

    async def fake_get_json(
        _url: str,
        _params: dict[str, Any] | None = None,
        _headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return {"result": {"data": rows}}

    monkeypatch.setattr(east_money.transport, "_get_json", fake_get_json)
    cn_treasury_yield = asyncio.run(east_money.fetch_cn_treasury_yield())
    assert cn_treasury_yield.ok is True
    assert cn_treasury_yield.date == Date(2026, 12, 18)
    assert cn_treasury_yield.y10 == 1.515e-2
    assert cn_treasury_yield.y2 == 1.0962e-2
    assert cn_treasury_yield.y5 == 1.276e-2
    assert cn_treasury_yield.y30 == 1.9701e-2
    assert cn_treasury_yield.spread_10y_2y == 4.188e-3

    us_ten_year_yield = asyncio.run(east_money.fetch_us_treasury_yield_latest())
    assert us_ten_year_yield == 4.81e-2
