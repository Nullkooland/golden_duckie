"""世铝网（有色宝长江）fallback for 长江有色 spot metals.

EastMoney ``push2`` is the only upstream for the ``157.*spot*`` series, so the
scraped daily table is what keeps ``get_metal_price`` alive during an outage.
The parsers are pinned against trimmed copies of the real page here; the site
answers 404 without a browser User-Agent, which our default headers send.
"""

import asyncio
from datetime import datetime as DateTime
from typing import Any

import pytest

from golden_duckie.astock_data import metal
from golden_duckie.astock_data.models import MetalKey
from golden_duckie.astock_data.sources import cnal
from golden_duckie.core.errors import GoldenDuckieError

LISTING = """
<ul class="news_list">
<li><a title="12月4日有色宝长江基本金属行情" target="_blank"
   href="https://market.cnal.com/changjiang/2026/12-04/1796350900673326.shtml">
   12月4日有色宝长江基本金属行情</a></li>
<li><a title="12月4日有色宝长江铝板价格行情" href="https://market.cnal.com/changjiang/2026/12-04/1796350941673327.shtml">
   12月4日有色宝长江铝板价格行情</a></li>
<li><a title="12月3日有色宝长江基本金属行情"
   href="//market.cnal.com/changjiang/2026/12-03/1796266260673268.shtml">
   12月3日有色宝长江基本金属行情</a></li>
</ul>
"""

ARTICLE = """
<h1 class="tit">12月4日有色宝长江基本金属行情</h1>
<div class="content_nav"><ul><li class="time">2026-12-04 10:21:39</li>
<li>来源：<a href="//www.cnal.com">有色宝</a></li></ul></div>
<div class="marketcontent">
<table><tbody>
<tr align="center"><th colspan="4">单位：元/吨</th></tr>
<tr align="center"><th>金属类别</th><th>价格区间</th><th>日均价</th><th>涨跌</th></tr>
<tr><td>1# 铜</td><td>100690-100710</td><td>100700</td><td>-200</td></tr>
<tr><td>A00铝</td><td>22380-22420</td><td>22400</td><td>-300</td></tr>
<tr><td>1# 铅</td><td>15700-15800</td><td>15750</td><td>100</td></tr>
<tr><td>0# 锌</td><td>23700-24700</td><td>24200</td><td>-10</td></tr>
<tr><td>1# 锌</td><td>24050-24150</td><td>24100</td><td>-10</td></tr>
<tr><td>1# 锡</td><td>330100-332100</td><td>331100</td><td>-4300</td></tr>
<tr><td>1# 镍</td><td>118550-121550</td><td>120050</td><td>-1200</td></tr>
</tbody></table>
<p class="editer">(责任编辑：淘淘)</p></div>
"""


def test_listing_keeps_only_the_daily_metals_article() -> None:
    articles = cnal._parse_listing(LISTING)
    assert [title for title, _ in articles] == [
        "12月4日有色宝长江基本金属行情",
        "12月3日有色宝长江基本金属行情",
    ]
    assert articles[0][1] == (
        "https://market.cnal.com/changjiang/2026/12-04/1796350900673326.shtml"
    )
    assert articles[1][1].startswith("https://market.cnal.com/changjiang/2026/12-03/")


def test_table_rows_carry_range_price_and_change() -> None:
    rows = cnal._parse_table(ARTICLE)
    aluminum = rows["a00铝"]
    assert (aluminum.price, aluminum.change) == (22400.0, -300.0)
    assert (aluminum.low, aluminum.high) == (22380.0, 22420.0)
    assert aluminum.as_of == DateTime.fromisoformat("2026-12-04T10:21:39")
    # 1# 锌 and 0# 锌 are different products; only 0# 锌 maps to the registry.
    assert rows["0#锌"].price == 24200.0
    assert rows["1#锌"].price == 24100.0
    assert set(rows) >= {"1#铜", "a00铝", "1#铅", "1#锡", "1#镍"}


def test_table_without_rows_is_an_error() -> None:
    with pytest.raises(GoldenDuckieError, match="no usable"):
        cnal._parse_table("<div class='marketcontent'></div>")


def test_metal_spot_falls_back_to_cnal_when_push2_dies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def push2_down(_secids: list[str]) -> dict[str, Any]:
        raise GoldenDuckieError("push2.eastmoney.com failed after 3 attempts: no route")

    async def cnal_rows(
        *, month: int | None = None, day: int | None = None
    ) -> dict[str, cnal.CNALSpotQuote]:
        return cnal._parse_table(ARTICLE)

    monkeypatch.setattr(metal.east_money, "fetch_quotes", push2_down)
    monkeypatch.setattr(cnal, "fetch_spot_quotes", cnal_rows)

    result = asyncio.run(metal.get_spot_quotes([MetalKey("aluminum")]))

    assert result.source == cnal.SOURCE_NAME
    assert result.as_of == DateTime.fromisoformat("2026-12-04T10:21:39")
    assert result.note is not None and "世铝网" in result.note
    quote = result.quotes[0]
    assert (quote.price, quote.change, quote.prev_close) == (22400.0, -300.0, 22700.0)
    assert quote.change_ratio == pytest.approx(-1.32e-2, abs=1e-4)
    assert (quote.low, quote.high) == (22380.0, 22420.0)


def test_metal_spot_prefers_east_money_when_it_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Snapshot:
        price = 22955.0
        change = 400.0
        change_ratio = 1.77e-2
        prev_close = 22555.0

    async def push2_ok(secids: list[str]) -> dict[str, Snapshot]:
        return {secid: Snapshot() for secid in secids}

    async def cnal_never(*args: object, **kwargs: object) -> dict[str, cnal.CNALSpotQuote]:
        raise AssertionError("the fallback must not run when push2 answers")

    monkeypatch.setattr(metal.east_money, "fetch_quotes", push2_ok)
    monkeypatch.setattr(cnal, "fetch_spot_quotes", cnal_never)

    result = asyncio.run(metal.get_spot_quotes([MetalKey("aluminum")]))

    assert result.source == metal.SPOT_METAL_SOURCE
    assert result.note == ""
    assert result.quotes[0].price == 22955.0


def test_both_spot_sources_failing_reports_both(monkeypatch: pytest.MonkeyPatch) -> None:
    async def push2_down(_secids: list[str]) -> dict[str, Any]:
        raise GoldenDuckieError("push2: no route")

    async def cnal_down(
        *, month: int | None = None, day: int | None = None
    ) -> dict[str, cnal.CNALSpotQuote]:
        raise GoldenDuckieError("世铝网: 404")

    monkeypatch.setattr(metal.east_money, "fetch_quotes", push2_down)
    monkeypatch.setattr(cnal, "fetch_spot_quotes", cnal_down)

    with pytest.raises(GoldenDuckieError) as excinfo:
        asyncio.run(metal.get_spot_quotes([MetalKey("aluminum")]))

    message = str(excinfo.value)
    assert "east_money: push2: no route" in message
    assert "世铝网: 404" in message
