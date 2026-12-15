"""Every market-code input must be an explicit secid."""

import asyncio

import pytest

from golden_duckie.astock_data import kline, quote
from golden_duckie.astock_data.identifiers import (
    ensure_fund_secid,
    parse_fund_secid,
    parse_secid,
)
from golden_duckie.astock_data.sources import east_money
from golden_duckie.astock_data.sources.east_money import fetch_board_stocks
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError
from golden_duckie.core.types import Adjust, MarketType, Period, SecID


def test_fund_nav_requires_a_150_secid() -> None:
    assert str(parse_fund_secid("150.000961")) == "150.000961"
    with pytest.raises(GoldenDuckieError, match=r"150\.xxxxxx"):
        parse_fund_secid("000961")
    assert ensure_fund_secid(SecID(MarketType.OTC_FUND, "000961")) == SecID(
        MarketType.OTC_FUND, "000961"
    )
    with pytest.raises(GoldenDuckieError, match=r"150\.xxxxxx"):
        ensure_fund_secid(SecID(MarketType.SH, "600519"))


def test_board_requires_a_90_secid() -> None:
    with pytest.raises(GoldenDuckieError, match=r"90\.BK"):
        asyncio.run(fetch_board_stocks(SecID(MarketType.SH, "BK0478")))


def test_quote_rejects_a_board_secid() -> None:
    with pytest.raises(GoldenDuckieError, match="board secid"):
        asyncio.run(quote.get_quote(SecID(MarketType.BOARD, "BK0478")))


def test_kline_rejects_a_board_secid() -> None:
    with pytest.raises(GoldenDuckieError, match="board secid"):
        asyncio.run(
            kline.get_series(SecID(MarketType.BOARD, "BK0478"), Period.DAILY, 5, Adjust.FORWARD)
        )


def test_secid_boundary_rejects_a_bare_code() -> None:
    with pytest.raises(InvalidInputError, match="invalid secid"):
        parse_secid("601899")


def test_clist_falls_back_to_push2delay(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_get_json(
        url: str, _params: dict[str, object] | None = None
    ) -> dict[str, object]:
        calls.append(url)
        if "push2.eastmoney.com" in url:
            raise GoldenDuckieError("primary blocked")
        return {"data": {"diff": [{"f12": "600941", "f14": "中国移动"}]}}

    monkeypatch.setattr(east_money.transport, "_get_json", fake_get_json)
    result = asyncio.run(fetch_board_stocks(SecID(MarketType.BOARD, "BK0500"), limit=1))
    assert result.num_stocks == 1
    assert any("push2delay.eastmoney.com" in url for url in calls)
