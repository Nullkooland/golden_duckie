"""Unified tools: get_flow, get_report and events."""

import asyncio
import json
from datetime import date as Date
from typing import Any, cast

import pydantic_core
import pytest

from golden_duckie.astock_data import models
from golden_duckie.astock_data.models import StockCode
from golden_duckie.astock_data.sources import east_money
from golden_duckie.core.types import MarketType, SecID


def test_market_fund_flow_rejects_stock_scope() -> None:
    with pytest.raises(ValueError):
        models.FundFlowScope("stock")


def test_fund_flow_maps_market_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_rank(
        _limit: int, market_segment: models.FundFlowMarketSegment
    ) -> models.FundFlow:
        return models.FundFlow(
            ok=True,
            scope=models.FundFlowScope.MARKET,
            num_flows=1,
            flows=[
                models.FundFlowRecord(
                    stock_code=StockCode("600519"),
                    name="贵州茅台",
                    price=1500.0,
                    change_ratio=1e-2,
                    main_net_inflow=1e8,
                    main_net_inflow_text="1.00亿",
                    main_net_ratio=5.0,
                    super_large_net=5e7,
                    large_net=5e7,
                    medium_net=0.0,
                    small_net=0.0,
                )
            ],
            num_flows_total=5000,
            has_more=True,
        )

    monkeypatch.setattr(east_money.fund_flow, "fetch_main_fund_rank", fake_rank)
    result = asyncio.run(
        east_money.fetch_market_fund_flow(
            scope=models.FundFlowScope.MARKET, market_segment=models.FundFlowMarketSegment.SH
        )
    )
    assert result.scope == "market"
    payload = json.loads(pydantic_core.to_json(result, fallback=str))
    assert payload["scope"] == "market"
    assert payload["num_flows"] == 1
    assert result.num_flows_total == 5000
    assert result.has_more is True
    assert isinstance(result.flows[0], models.FundFlowRecord)


def test_stock_events_rejects_research_kind() -> None:
    with pytest.raises(ValueError):
        asyncio.run(
            east_money.fetch_stock_events(
                SecID(MarketType.SH, "601899"), kind=cast(Any, "research")
            )
        )


def test_research_reports_keep_days_and_hits(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_research(code: SecID, _limit: int, days: int) -> models.ResearchReport:
        return models.ResearchReport(
            ok=True,
            secid=code,
            name="紫金矿业",
            num_days=days or None,
            num_reports_all=12,
            num_reports=1,
            reports=[
                models.ResearchReportRecord(
                    date=Date(2026, 12, 1),
                    title="test",
                    org="某券商",
                    rating="买入",
                    previous_rating=None,
                    rating_change="首次覆盖",
                    rating_change_code=None,
                    researcher="张三",
                    industry="有色金属",
                    forecast=models.ResearchForecast(
                        this_year=models.ForecastYear(year=2026, eps=1.0, pe=10.0),
                        next_year=models.ForecastYear(year=2027, eps=1.2, pe=8.3),
                        year_after=models.ForecastYear(year=2028, eps=1.4, pe=7.1),
                    ),
                    pdf_url=None,
                    report_info_code=None,
                )
            ],
            has_more=True,
        )

    monkeypatch.setattr(east_money, "fetch_research_reports", fake_research)
    result = asyncio.run(east_money.fetch_research_reports(SecID(MarketType.SH, "601899"), 5, 30))
    assert result.num_days == 30
    assert result.num_reports_all == 12
    assert result.num_reports == 1
    assert result.has_more is True
    assert isinstance(result.reports[0], models.ResearchReportRecord)
    payload = json.loads(pydantic_core.to_json(result, fallback=str))
    assert payload["reports"][0]["org"] == "某券商"


def test_financial_report_returns_all_sections(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_datacenter(report: str, **_kwargs: object) -> list[dict[str, Any]]:
        if report == east_money.REPORT_FINANCIAL:
            return [
                {
                    "SECURITY_NAME_ABBR": "紫金矿业",
                    "BOARD_NAME": "有色金属",
                    "QDATE": "2026Q3",
                    "REPORTDATE": "2026-09-30 00:00:00",
                    "TOTAL_OPERATE_INCOME": 1.0,
                    "PARENT_NETPROFIT": 0.5,
                }
            ]
        if report == east_money.STATEMENT_REPORTS[models.StatementKind.INCOME]:
            return [{"SECURITY_NAME_ABBR": "紫金矿业", "REPORT_DATE": "2026-09-30 00:00:00"}]
        if report == east_money.STATEMENT_REPORTS[models.StatementKind.BALANCE]:
            return [{"SECURITY_NAME_ABBR": "紫金矿业", "REPORT_DATE": "2026-06-30 00:00:00"}]
        return []

    monkeypatch.setattr(east_money.transport, "_get_datacenter", fake_datacenter)
    result = asyncio.run(
        east_money.fetch_financial_report(SecID(MarketType.SH, "601899"), periods=1)
    )
    assert len(result.summary) == 1
    assert len(result.income) == 1
    assert len(result.balance) == 1
    assert result.cashflow == []
    assert result.num_rows == 3
    assert result.has_more is True
    assert result.name == "紫金矿业"
    assert result.industry is None
