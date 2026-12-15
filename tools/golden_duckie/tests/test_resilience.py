"""Resilience regression checks for fallback and error-classification rules."""

import asyncio

import pytest

from golden_duckie.astock_data import contracts, market, oil
from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.models import (
    Instrument,
    OilKey,
    SnapshotCategory,
    SnapshotGroup,
)
from golden_duckie.core.errors import (
    GoldenDuckieError,
    SourcePayloadError,
    SourceUnavailableError,
)
from golden_duckie.core.http import _retry_override
from golden_duckie.core.types import MarketType, SecID


def _snapshot(secid: SecID, *, name: str, price: float, source: str) -> contracts.QuotePayload:
    return contracts.QuotePayload(
        symbol_code=secid.code,
        name=name,
        price=price,
        change=None,
        change_ratio=None,
        open=None,
        high=None,
        low=None,
        prev_close=None,
        limit_up=None,
        limit_down=None,
        avg_price=None,
        volume_lots=None,
        amount=None,
        turnover_rate=None,
        amplitude=None,
        volume_ratio=None,
        pe=None,
        pe_ttm=None,
        pb=None,
        total_market_cap=None,
        float_market_cap=None,
        as_of=None,
        source=source,
    )


def test_run_fallback_fails_fast_only_before_the_last_source() -> None:
    seen: list[tuple[str, int | None]] = []

    async def fail(name: str) -> None:
        policy = _retry_override.get()
        seen.append((name, policy.max_num_attempts if policy is not None else None))
        raise SourceUnavailableError(f"{name} down")

    with pytest.raises(GoldenDuckieError) as caught:
        asyncio.run(
            run_fallback(
                [
                    FallbackSource("primary", lambda: fail("primary"), primary=True),
                    FallbackSource("backup", lambda: fail("backup")),
                ],
                context="test",
                build_error=lambda detail: detail,
            )
        )

    assert "primary" in str(caught.value)
    assert "backup" in str(caught.value)
    assert seen == [("primary", 1), ("backup", None)]


def test_oil_empty_primary_payload_still_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def east_money_empty(_secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        return {}

    async def tencent_none(_secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        return {}

    async def yahoo_brent(secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        brent = SecID(MarketType.ICE, "B00Y")
        assert brent in secids
        return {brent: _snapshot(brent, name="Brent", price=74.0, source="yahoo")}

    async def sina_none(_secid: SecID) -> None:
        return None

    monkeypatch.setattr(oil.east_money, "fetch_quotes", east_money_empty)
    monkeypatch.setattr(oil.tencent, "fetch_futures_quotes", tencent_none)
    monkeypatch.setattr(oil.sina, "fetch_futures_quote", sina_none)
    monkeypatch.setattr(oil.yahoo, "fetch_quotes", yahoo_brent)
    result = asyncio.run(oil.get_quotes([OilKey.BRENT]))
    assert result.num_quotes == 1
    assert result.quotes[0].price == 74.0
    assert "Yahoo Finance" in result.source


def test_oil_falls_back_to_sina_futures_before_yahoo(monkeypatch: pytest.MonkeyPatch) -> None:
    from golden_duckie.astock_data.models import OilKey

    sc = SecID(MarketType.INE, "scm")

    async def east_money_down(*_args: object, **_kwargs: object) -> None:
        raise SourceUnavailableError("down")

    async def tencent_empty(_secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        return {}

    async def sina_sc(secid: SecID) -> contracts.QuotePayload | None:
        if secid != sc:
            return None
        return _snapshot(secid, name="上海原油", price=577.8, source="sina")

    async def yahoo_should_not_run(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Yahoo should not be reached when Sina futures covers the oil")

    monkeypatch.setattr(oil.east_money, "fetch_quotes", east_money_down)
    monkeypatch.setattr(oil.tencent, "fetch_futures_quotes", tencent_empty)
    monkeypatch.setattr(oil.sina, "fetch_futures_quote", sina_sc)
    monkeypatch.setattr(oil.yahoo, "fetch_quotes", yahoo_should_not_run)

    result = asyncio.run(oil.get_quotes([OilKey.SC]))
    assert result.source == "新浪 · 东财不可用"
    assert result.num_quotes == 1
    assert result.quotes[0].price == 577.8


def test_snapshot_uses_sina_futures_for_missing_futures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    aum = SecID(MarketType.SHFE, "aum")

    async def east_money_down(*_args: object, **_kwargs: object) -> None:
        raise SourceUnavailableError("eastmoney down")

    async def tencent_groups(
        entries: list[Instrument], selected: list[SnapshotCategory]
    ) -> dict[str, SnapshotGroup]:
        del entries, selected
        return {}

    async def us10y_down() -> None:
        raise SourceUnavailableError("eastmoney us10y down")

    async def sina_aum(secid: SecID) -> contracts.QuotePayload | None:
        if secid != aum:
            return None
        return _snapshot(secid, name="沪金主连", price=779.14, source="sina")

    async def yahoo_fills(_secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        return {}

    monkeypatch.setattr(market.east_money, "fetch_quotes", east_money_down)
    monkeypatch.setattr(market, "_fetch_tencent_snapshot_groups", tencent_groups)
    monkeypatch.setattr(market.east_money, "fetch_us_treasury_yield_latest", us10y_down)
    monkeypatch.setattr(market.sina, "fetch_futures_quote", sina_aum)
    monkeypatch.setattr(market.yahoo, "fetch_quotes", yahoo_fills)

    result = asyncio.run(market.get_snapshot([SnapshotCategory.GOLD]))
    assert result.num_quotes == 1
    assert result.groups["gold"].quotes[0].secid == aum
    assert "新浪" in result.source


def test_snapshot_survives_tencent_failure_and_falls_back_to_yahoo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def east_money_down(*_args: object, **_kwargs: object) -> None:
        raise SourceUnavailableError("eastmoney down")

    async def tencent_down(
        entries: list[Instrument], selected: list[SnapshotCategory]
    ) -> dict[str, SnapshotGroup]:
        del entries, selected
        raise SourceUnavailableError("tencent down")

    async def us10y_down() -> None:
        raise SourceUnavailableError("eastmoney us10y down")

    async def yahoo_fills(secids: list[SecID]) -> dict[SecID, contracts.QuotePayload]:
        us10y = SecID(MarketType.US_TREASURY, "US10Y")
        assert us10y in secids
        return {us10y: _snapshot(us10y, name="US 10Y", price=4.2, source="yahoo")}

    monkeypatch.setattr(market.east_money, "fetch_quotes", east_money_down)
    monkeypatch.setattr(market, "_fetch_tencent_snapshot_groups", tencent_down)
    monkeypatch.setattr(market.east_money, "fetch_us_treasury_yield_latest", us10y_down)
    monkeypatch.setattr(market.yahoo, "fetch_quotes", yahoo_fills)
    result = asyncio.run(market.get_snapshot([SnapshotCategory.FX_BOND]))
    assert result.num_quotes == 1
    assert result.groups["fx_bond"].quotes[0].secid == SecID(MarketType.US_TREASURY, "US10Y")
    assert "Yahoo Finance" in result.source


def test_source_payload_error_is_a_domain_error_for_fallback() -> None:
    async def primary() -> None:
        raise SourcePayloadError("schema changed")

    async def backup() -> str:
        return "ok"

    assert (
        asyncio.run(
            run_fallback(
                [
                    FallbackSource("primary", primary, primary=True),
                    FallbackSource("backup", backup),
                ],
                context="test",
                build_error=lambda detail: detail,
            )
        )
        == "ok"
    )
