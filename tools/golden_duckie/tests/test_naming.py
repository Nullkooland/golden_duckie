"""Guard the public object-noun naming contract."""

import dataclasses
from collections.abc import Callable
from typing import get_type_hints

import polars as pl

from golden_duckie.astock_analysis import (
    analyze,
    arithmetic,
    consensus_validation,
    market_erp,
)
from golden_duckie.astock_analysis import models as analysis_models
from golden_duckie.astock_data import contracts, fund, kline, metal, oil
from golden_duckie.astock_data import models as data_models
from golden_duckie.astock_data.models import (
    DatasetStats,
    FundNavSeries,
    KlineSeries,
    MetalSpotQuotes,
    OilQuotes,
    StockFundFlowPoint,
)
from golden_duckie.astock_data.sources import cnal, sge
from golden_duckie.astock_data.sources.east_money import fund as fund_source
from golden_duckie.astock_data.storage import kline as kline_storage
from golden_duckie.astock_data.storage.stock import fund_flow as flow_storage
from golden_duckie.portfolio import calc
from golden_duckie.portfolio.presenters.responses import PortfolioValuationView


def _return_type(func: Callable[..., object]) -> object:
    return get_type_hints(func)["return"]


def test_renamed_public_functions_return_matching_models() -> None:
    assert _return_type(kline.get_series) is KlineSeries
    assert _return_type(metal.get_spot_quotes) is MetalSpotQuotes
    assert _return_type(oil.get_quotes) is OilQuotes
    assert _return_type(fund.get_nav_series) is FundNavSeries
    assert _return_type(cnal.fetch_spot_quotes) == dict[str, cnal.CNALSpotQuote]
    assert _return_type(sge.fetch_gold_bars) == list[sge.SGEBar]
    assert _return_type(market_erp.build_implied_erp_frame) is pl.DataFrame
    assert _return_type(calc.calculate_valuation) is PortfolioValuationView
    assert _return_type(analyze.analyze_frame) is analysis_models.IndicatorAnalysis
    assert (
        _return_type(consensus_validation.compare_forecasts) is analysis_models.ForecastComparison
    )
    assert _return_type(arithmetic.eval_arithmetic_expr) is analysis_models.ArithmeticEvaluation


def test_storage_renames_follow_returned_types() -> None:
    assert _return_type(kline_storage.load_frame) is pl.DataFrame
    assert _return_type(kline.load_series) is KlineSeries
    assert _return_type(kline_storage.list_dataset_stats) == list[DatasetStats]
    assert _return_type(flow_storage.load_points) == list[StockFundFlowPoint]


def test_kline_models_use_business_types_and_composition() -> None:
    assert hasattr(data_models, "KlineStorageMetadata")
    assert not hasattr(data_models, "StoredKlineBar")
    assert not hasattr(data_models, "StoredKlineSeries")
    assert not hasattr(data_models, "_KlineBar")
    field_names = {field.name for field in dataclasses.fields(KlineSeries)}
    assert "bars" in field_names
    assert "data" not in field_names
    assert not hasattr(data_models, "KlineRows")
    assert not hasattr(data_models, "KlineColumns")
    assert "metadata" in field_names
    assert "klines" not in field_names
    assert "bars" in contracts.KlinePayload.__required_keys__
    assert "rows" not in contracts.KlinePayload.__required_keys__


def test_old_function_names_are_removed() -> None:
    assert not hasattr(kline, "parse_row")
    assert not hasattr(kline, "get_bars")
    assert not hasattr(kline_storage, "load_bars")
    assert not hasattr(kline_storage, "list_datasets")
    assert not hasattr(flow_storage, "load_rows")
    assert not hasattr(metal, "get_spots")
    assert not hasattr(oil, "get_price")
    assert not hasattr(fund, "get_nav")
    assert not hasattr(fund_source, "build_nav_series")
    assert not hasattr(contracts, "parse_bar")
    assert not hasattr(analysis_models, "StockAnalysis")
    assert not hasattr(analysis_models, "StockConsensusCrossValidation")
    assert not hasattr(analysis_models, "Calculation")
