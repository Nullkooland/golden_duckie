from datetime import date

import backtest_helpers as backtest
import polars as pl
import pytest


def test_build_quarterly_fundamentals_ttm() -> None:
    income = pl.DataFrame(
        {
            "year": [2024, 2024, 2025],
            "quarter": [2, 4, 2],
            "notice_date": [
                date(2024, 8, 20),
                date(2025, 3, 20),
                date(2025, 8, 20),
            ],
            "report_date": [
                date(2024, 6, 30),
                date(2024, 12, 31),
                date(2025, 6, 30),
            ],
            "operating_profit": [100.0, 200.0, 120.0],
            "finance_expense": [4.0, 10.0, 5.0],
            "investment_income": [8.0, 20.0, 10.0],
            "fair_value_change_income": [1.0, 4.0, 2.0],
            "other_income": [2.0, 5.0, 3.0],
            "asset_disposal_income": [1.0, 2.0, 1.0],
            "income_tax": [16.0, 40.0, 20.0],
            "total_profit": [80.0, 200.0, 100.0],
            "interest_expense": [3.0, 8.0, 4.0],
        }
    )
    balance = pl.DataFrame(
        {
            "year": [2024, 2024, 2025],
            "quarter": [2, 4, 2],
            "notice_date": [
                date(2024, 8, 20),
                date(2025, 3, 20),
                date(2025, 8, 20),
            ],
            "report_date": [
                date(2024, 6, 30),
                date(2024, 12, 31),
                date(2025, 6, 30),
            ],
            "total_equity": [400.0, 450.0, 500.0],
            "interest_bearing_debt": [80.0, 90.0, 100.0],
            "cash": [80.0, 90.0, 100.0],
        }
    )
    result = backtest.build_quarterly_fundamentals(income, balance, secid="1.600941")
    assert {"nopat_yoy", "roic_yoy"} <= set(result.columns)
    row = result.filter((pl.col("year") == 2025) & (pl.col("quarter") == 2)).row(0, named=True)
    assert row["ebit_ttm"] == pytest.approx(196.0)
    assert row["tax_rate"] == pytest.approx(0.20)
    assert row["nopat_ttm"] == pytest.approx(156.8)
    assert row["ic_avg"] == pytest.approx(450.0)
    assert row["roic"] == pytest.approx(156.8 / 450.0 * 100.0)
    assert row["ttm_interest_expense"] == pytest.approx(9.0)


def test_build_beta_series_blume() -> None:
    dates = [date(2024, 1, day) for day in range(1, 9)]
    bench = [100.0 * (1.1**i) for i in range(8)]
    stock = [50.0 * (1.1**i) for i in range(8)]
    out = backtest.build_beta_series(
        pl.DataFrame({"date": dates, "close": stock}),
        pl.DataFrame({"date": dates, "close": bench}),
        window=4,
    )
    row = out.tail(1).row(0, named=True)
    assert row["raw_beta"] == pytest.approx(1.0, abs=1e-6)
    assert row["adjusted_beta"] == pytest.approx(1.0, abs=1e-6)


def test_attach_wacc_and_unexpected() -> None:
    periods = []
    year, quarter = 2023, 1
    for i in range(9):
        periods.append((year, quarter, date(year, min(quarter * 3, 12), 28), 10.0 + i))
        quarter += 1
        if quarter > 4:
            quarter = 1
            year += 1
    panel = pl.DataFrame(
        {
            "secid": ["1.600941"] * 9,
            "year": [p[0] for p in periods],
            "quarter": [p[1] for p in periods],
            "report_date": [p[2] for p in periods],
            "notice_date": [p[2] for p in periods],
            "roic": [p[3] for p in periods],
            "tax_rate": [0.20] * 9,
            "total_equity": [900.0] * 9,
            "interest_bearing_debt": [100.0] * 9,
            "ttm_interest_expense": [5.0] * 9,
            "avg_debt": [100.0] * 9,
        }
    )
    beta = pl.DataFrame(
        {
            "secid": ["1.600941"],
            "date": [date(2023, 1, 1)],
            "raw_beta": [1.0],
            "adjusted_beta": [1.0],
        }
    )
    out = backtest.attach_wacc_and_unexpected_factor(
        panel,
        beta,
        risk_free=1.5207,
        equity_risk_premium=5.1,
    )
    last = out.tail(1).row(0, named=True)
    expected_wacc = 0.9 * (1.5207 + 1.0 * 5.1) + 0.1 * 5.0 * (1.0 - 0.20)
    assert last["wacc"] == pytest.approx(expected_wacc)
    assert last["roic_wacc"] == pytest.approx(18.0 - expected_wacc)
    assert last["unexpected_roic_wacc"] is not None
    assert out.head(1).row(0, named=True)["unexpected_roic_wacc"] is None
    rf_series = pl.DataFrame({"date": [date(2023, 1, 1)], "risk_free": [2.0]})
    out_hist = backtest.attach_wacc_and_unexpected_factor(
        panel,
        beta,
        risk_free=1.5207,
        risk_free_series=rf_series,
        equity_risk_premium=5.1,
    )
    hist_last = out_hist.tail(1).row(0, named=True)
    expected_hist = 0.9 * (2.0 + 1.0 * 5.1) + 0.1 * 5.0 * (1.0 - 0.20)
    assert hist_last["wacc"] == pytest.approx(expected_hist)


def test_compute_industry_beta_prior() -> None:
    dates = [date(2024, 1, day) for day in range(1, 9)]
    bench = pl.DataFrame({"date": dates, "close": [100.0 * (1.1**i) for i in range(8)]})
    rows = []
    for secid, base in (("A", 50.0), ("B", 50.0)):
        for d, close in zip(dates, [base * (1.1**i) for i in range(8)], strict=True):
            rows.append({"secid": secid, "date": d, "close": close})
    prior = backtest.compute_industry_beta_prior(pl.DataFrame(rows), bench, window=4)
    assert prior.sample_count == 2
    assert prior.median_beta == pytest.approx(1.0, abs=1e-6)
    assert prior.mean_beta == pytest.approx(1.0, abs=1e-6)


def test_neutralize_factor_industry_and_size() -> None:
    d = date(2022, 1, 31)
    panel = pl.DataFrame(
        {
            "date": [d] * 6,
            "secid": ["A", "B", "C", "D", "E", "F"],
            "industry": ["x", "x", "x", "y", "y", "y"],
            "factor": [10.0, 20.0, 30.0, 1.0, 2.0, 3.0],
            "market_cap": [10.0, 100.0, 1000.0, 10.0, 100.0, 1000.0],
        }
    )
    out = backtest.neutralize_factor_exposure(panel, factor_col="factor", industry_col="industry")
    for industry in ("x", "y"):
        mean = (
            out.filter(pl.col("industry") == industry)
            .select(pl.col("factor_neutral").mean())
            .item()
        )
        assert mean == pytest.approx(0.0)
    sized = panel.with_columns((pl.col("market_cap").log() * 2.0).alias("factor"))
    out_size = backtest.neutralize_factor_exposure(
        sized, factor_col="factor", market_cap_col="market_cap"
    )
    residuals = out_size.select(pl.col("factor_neutral").abs().max()).item()
    assert residuals is not None and residuals == pytest.approx(0.0, abs=1e-10)


def test_reconstruct_forward_adjusted_close() -> None:
    dates = [date(2024, 1, day) for day in range(1, 7)]
    raw = pl.DataFrame({"date": dates, "close": [100.0, 105.0, 110.0, 55.0, 57.0, 60.0]})
    actions = pl.DataFrame(
        {
            "ex_date": [date(2024, 1, 4)],
            "cash": [5.0],
            "bonus": [0.0],
            "transfer": [1.0],
        }
    )
    out = backtest.reconstruct_forward_adjusted_close(raw, actions)
    values = out["adjusted_close"].to_list()
    assert values[:3] == pytest.approx([47.5, 50.0, 52.5])
    assert values[3:] == pytest.approx([55.0, 57.0, 60.0])


def test_build_domain_growth_factor() -> None:
    d = date(2022, 1, 31)
    panel = pl.DataFrame(
        {
            "date": [d] * 5,
            "secid": ["A", "B", "C", "D", "E"],
            "roic_wacc": [5.0, 6.0, 7.0, -1.0, -2.0],
            "nopat_yoy": [10.0, 20.0, 30.0, 10.0, 20.0],
            "roic_yoy": [1.0, 2.0, 3.0, -5.0, 5.0],
        }
    )
    out = backtest.build_domain_growth_score(panel)
    scores = {r["secid"]: r for r in out.iter_rows(named=True)}
    assert scores["A"]["domain"] == "creator"
    assert scores["C"]["domain_growth_score"] == pytest.approx(1.0)
    assert scores["A"]["domain_growth_score"] == pytest.approx(0.0)
    assert scores["E"]["domain"] == "improver"
    assert scores["E"]["domain_growth_score"] == pytest.approx(1.0)
    assert scores["D"]["domain_growth_score"] == pytest.approx(0.0)


def test_run_factor_backtest_perfect_signal() -> None:
    rows = []
    for d in (date(2022, 1, 31), date(2022, 2, 28), date(2022, 3, 31)):
        for i in range(6):
            factor = float(i + 1)
            rows.append(
                {
                    "date": d,
                    "secid": f"S{i}",
                    "factor": factor,
                    "fwd_ret": factor * 1e-2,
                    "bench_ret": 5e-3,
                }
            )
    panel = pl.DataFrame(rows)
    result = backtest.run_factor_backtest(
        panel,
        factor_col="factor",
        top_n=2,
        min_universe=4,
        risk_free=0.0,
    )
    assert result.periods == 3
    assert result.ic_mean == pytest.approx(1.0)
    assert result.long_cagr is not None and result.long_cagr > 0.0
    assert result.long_cagr_net is not None
    assert result.long_cagr_net <= result.long_cagr
    assert result.turnover is not None and result.turnover > 0.0
    assert result.long_short_cagr is not None and result.long_short_cagr > 0.0
    assert result.excess_vs_benchmark is not None
    assert result.excess_vs_benchmark > 0.0
    assert result.average_holdings == pytest.approx(2.0)
