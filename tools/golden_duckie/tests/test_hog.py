"""Hog prices: the CSRF handshake and the payload parsing.

soozhu.com rejects httpx's TLS fingerprint, so the transport is curl_cffi with a
browser impersonation. These tests swap the session for a stub and pin the two
things that break silently: the form we post, and how junk rows are filtered.
"""

import asyncio
import json
from collections.abc import Iterator
from datetime import date as Date
from typing import Any, ClassVar, Self, cast

import pytest
from curl_cffi.requests.errors import RequestsError

from golden_duckie.astock_data import hog
from golden_duckie.astock_data.models import HogProduct, HogQueryMode, HogSpec
from golden_duckie.astock_data.sources import soozhu as hog_source
from golden_duckie.core.errors import (
    GoldenDuckieError,
    HostCoolingDownError,
    SourceUnavailableError,
)

PAGE = (
    '<html><form><input type="hidden" name="csrfmiddlewaretoken" value="TOKEN123" /></form></html>'
)

NATION = [
    ["2026/12/01", 9.70],
    ["2026/12/02", 9.69],
    ["2026/12/03", 9.68],
    ["2026/12/04", 0],
    ["", 1.0],
    ["2026/12/05", "junk"],
]


class FakeResponse:
    def __init__(self, text: str, status: int = 200) -> None:
        self.text = text
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RequestsError(f"HTTP {self.status_code}")


class FakeSession:
    """Records the calls the transport makes; answers with canned payloads."""

    instances: ClassVar[list[FakeSession]] = []

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.page = PAGE
        self.body = json.dumps({"nationlist": NATION, "datalist": NATION})
        self.error: Exception | None = None
        self.get_calls: list[dict[str, Any]] = []
        self.post_calls: list[dict[str, Any]] = []
        FakeSession.instances.append(self)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    async def get(self, url: str, **kwargs: object) -> FakeResponse:
        self.get_calls.append({"url": url, **kwargs})
        if self.error is not None:
            raise self.error
        return FakeResponse(self.page)

    async def post(self, url: str, **kwargs: object) -> FakeResponse:
        self.post_calls.append({"url": url, **kwargs})
        if self.error is not None:
            raise self.error
        return FakeResponse(self.body)


@pytest.fixture(autouse=True)
def _stub(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    FakeSession.instances = []
    hog._HOG_CACHE.clear()
    hog._HOG_FAILURES.clear()
    hog._HOG_COOLDOWN_UNTIL.clear()
    hog._HOG_LOCKS.clear()
    monkeypatch.setattr(hog, "_HOG_RETRY_DELAYS", (0.0, 0.0))
    monkeypatch.setattr(hog, "_HOG_JITTER_SECONDS", 0.0)
    monkeypatch.setattr(hog_source, "AsyncSession", FakeSession)
    yield
    hog._HOG_CACHE.clear()
    hog._HOG_FAILURES.clear()
    hog._HOG_COOLDOWN_UNTIL.clear()
    hog._HOG_LOCKS.clear()


def last_session() -> FakeSession:
    assert FakeSession.instances, "no session was opened"
    return FakeSession.instances[-1]


def test_product_mapping_matches_soozhu_ids() -> None:
    """Pinned from a live probe of ``/price/data/center/``.

    ``indid`` is what distinguishes the series upstream, and soozhu numbers them
    without documentation — if these move, the hog prices silently become a
    different animal.
    """
    assert {product.value for product in HogProduct} == {
        "national",
        "piglet",
        "sow",
        "pork",
        "corn",
        "soymeal",
        "lean_futures",
    }
    assert "lean" not in HogProduct.__members__.values(), "出栏均价 already is the lean series"

    expected = {
        HogProduct.NATIONAL: (HogQueryMode.YEAR_TREND, None, "元/kg"),
        HogProduct.PIGLET: (HogQueryMode.PRICE_TREND, 4, "元/头"),
        HogProduct.SOW: (HogQueryMode.PRICE_TREND, 6, "元/头"),
        HogProduct.PORK: (HogQueryMode.PRICE_TREND, 7, "元/kg"),
        HogProduct.CORN: (HogQueryMode.PRICE_TREND, 8, "元/kg"),
        HogProduct.SOYMEAL: (HogQueryMode.PRICE_TREND, 9, "元/kg"),
    }
    for product, (action, indicator_id, unit) in expected.items():
        product_spec = hog_source.HOG_PRODUCTS[product]
        assert (product_spec.query_mode, product_spec.indicator_id, product_spec.unit) == (
            action,
            indicator_id,
            unit,
        ), product


def test_every_product_has_a_spec() -> None:
    assert set(hog.HOG_PRODUCTS) == set(HogProduct), "an enum value without a spec breaks the tool"
    assert set(hog_source.HOG_PRODUCTS) == set(HogProduct) - {HogProduct.LEAN_FUTURES}


def test_unknown_product_is_rejected() -> None:
    with pytest.raises(ValueError, match="lean"):
        asyncio.run(hog.get_price(cast(Any, "lean"), days=5))


def test_transport_impersonates_a_browser() -> None:
    asyncio.run(hog.get_price(HogProduct.NATIONAL, days=3))
    session = last_session()
    assert session.kwargs["impersonate"] == hog_source.SOOZHU_IMPERSONATE
    assert session.kwargs["allow_redirects"] is True
    # the page fetch is what plants the session cookie, so it must come first
    assert session.get_calls and session.post_calls


def test_post_carries_csrf_and_product_form() -> None:
    asyncio.run(hog.get_price(HogProduct.PIGLET, days=2))
    post = last_session().post_calls[-1]
    assert post["data"]["csrfmiddlewaretoken"] == "TOKEN123"
    assert post["data"]["act"] == "pricetrend"
    assert post["data"]["indid"] == "4"
    assert post["referer"] == hog_source.SOOZHU_URL
    assert post["headers"]["X-Requested-With"] == "XMLHttpRequest"


def test_national_product_sends_no_indicator_id() -> None:
    asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    post = last_session().post_calls[-1]
    assert post["data"]["act"] == "yeartrend"
    assert "indid" not in post["data"]


def test_missing_csrf_token_is_reported() -> None:
    original = FakeSession.__init__

    def without_token(self: FakeSession, **kwargs: object) -> None:
        original(self, **kwargs)
        self.page = "<html>blocked</html>"

    FakeSession.__init__ = without_token
    try:
        with pytest.raises(GoldenDuckieError, match="CSRF token"):
            asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    finally:
        FakeSession.__init__ = original


def test_requests_error_becomes_a_domain_error() -> None:
    original = FakeSession.__init__

    def failing(self: FakeSession, **kwargs: object) -> None:
        original(self, **kwargs)
        self.error = RequestsError("connection reset")

    FakeSession.__init__ = failing
    try:
        with pytest.raises(GoldenDuckieError, match="request failed: connection reset"):
            asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    finally:
        FakeSession.__init__ = original


def test_payload_rows_are_cleaned_and_sorted() -> None:
    rows = hog_source._parse_hog_points(
        {"nationlist": NATION}, hog_source.HOG_PRODUCTS[HogProduct.NATIONAL]
    )
    assert [row.date for row in rows] == [Date(2026, 12, 1), Date(2026, 12, 2), Date(2026, 12, 3)]
    assert [row.price for row in rows] == [9.70, 9.69, 9.68], "0 / blank / junk rows are dropped"


def test_non_json_body_is_reported() -> None:
    with pytest.raises(GoldenDuckieError, match="non-JSON"):
        hog_source._parse_json_payload("<html>nope</html>")


def test_result_arithmetic() -> None:
    result = asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    assert result.product == "national"
    assert result.unit == "元/kg"
    assert result.num_points == 2, "the window keeps the last N valid points"
    assert result.num_points_available == 3, "junk rows never enter the history"
    assert result.latest.date == Date(2026, 12, 3)
    assert result.latest.price == 9.68
    assert result.latest.change == -1e-2
    assert result.changes["1d"] == pytest.approx(-1e-3, abs=1e-4)
    assert result.window.high_date == Date(2026, 12, 2)  # the window is the last 2 points


def test_second_call_hits_the_cache() -> None:
    asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    assert len(FakeSession.instances) == 1, "the 10-minute cache should absorb the repeat"


def test_transient_request_error_is_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def flaky(
        _product_spec: HogSpec,
    ) -> dict[str, object]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise SourceUnavailableError("temporary network error")
        return {"nationlist": NATION}

    monkeypatch.setattr(hog_source, "_fetch_soozhu", flaky)
    result = asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    assert calls == 2
    assert result.num_points == 2
    assert result.stale is False


def test_stale_cache_is_served_when_source_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fresh = asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    assert fresh.stale is False
    timestamp, rows = hog._HOG_CACHE[HogProduct.NATIONAL.value]
    hog._HOG_CACHE[HogProduct.NATIONAL.value] = (
        timestamp - hog._HOG_CACHE_SECONDS - 1,
        rows,
    )

    async def failing(_product_spec: HogSpec) -> dict[str, object]:
        raise SourceUnavailableError("soozhu down")

    monkeypatch.setattr(hog_source, "_fetch_soozhu", failing)
    stale = asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    assert stale.stale is True
    assert stale.num_points == 2


def test_repeated_failures_open_a_host_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing(_product_spec: HogSpec) -> dict[str, object]:
        raise SourceUnavailableError("soozhu down")

    monkeypatch.setattr(hog_source, "_fetch_soozhu", failing)
    for _ in range(hog._HOG_COOLDOWN_THRESHOLD):
        with pytest.raises(GoldenDuckieError):
            asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
    with pytest.raises(HostCoolingDownError, match="cooling down"):
        asyncio.run(hog.get_price(HogProduct.NATIONAL, days=2))
