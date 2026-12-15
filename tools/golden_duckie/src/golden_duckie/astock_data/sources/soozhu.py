"""Daily spot hog prices from soozhu.com."""

import json
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import date as Date
from typing import Any, cast

from curl_cffi.requests import AsyncSession
from curl_cffi.requests.errors import RequestsError

from golden_duckie.astock_data.models import (
    HogPoint,
    HogProduct,
    HogQueryMode,
    HogSpec,
)
from golden_duckie.core.errors import SourcePayloadError, SourceUnavailableError
from golden_duckie.core.parse import parse_float

SOOZHU_URL: str = "https://www.soozhu.com/price/data/center/"
HOG_PRODUCTS: dict[HogProduct, HogSpec] = {
    # soozhu's 出栏均价 IS its 瘦肉型肉猪 series: `act=yeartrend` and
    # `act=pricetrend&indid=1` 返回同一份数据（2026-12 实测 15 天逐日相同，响应里的
    # ``ind.name`` 都是「瘦肉型肉猪(110kg左右)」），只是 yeartrend 给 200 点、
    # pricetrend 给 15 点。所以这里只有一个全国序列，不要再加 lean。
    #
    # 已停更的 indid（不要再接）：2 出栏良杂猪、3 出栏土杂肉猪、5 良杂仔猪。
    # 10 小麦麸（元/公斤）也还在更新，需要时按下面的模式加一行即可。
    HogProduct.NATIONAL: HogSpec(
        label="全国出栏均价", unit="元/kg", query_mode=HogQueryMode.YEAR_TREND
    ),
    HogProduct.PIGLET: HogSpec(
        label="全国三元仔猪", unit="元/头", query_mode=HogQueryMode.PRICE_TREND, indicator_id=4
    ),
    HogProduct.SOW: HogSpec(
        label="全国后备二元母猪", unit="元/头", query_mode=HogQueryMode.PRICE_TREND, indicator_id=6
    ),
    # 屠宰/零售端：猪价 ↔ 肉价价差，用来判断屠宰环节是否在挤压养殖利润
    HogProduct.PORK: HogSpec(
        label="普通猪肉（零售）", unit="元/kg", query_mode=HogQueryMode.PRICE_TREND, indicator_id=7
    ),
    # 成本端：猪价跌 + 饲料涨 = 养殖利润双杀，比单看猪价更早预警
    HogProduct.CORN: HogSpec(
        label="玉米(14%水分)", unit="元/kg", query_mode=HogQueryMode.PRICE_TREND, indicator_id=8
    ),
    HogProduct.SOYMEAL: HogSpec(
        label="豆粕(43%)", unit="元/kg", query_mode=HogQueryMode.PRICE_TREND, indicator_id=9
    ),
}
_SOOZHU_TIMEOUT_SECONDS: float = 20.0
# soozhu.com rejects httpx's TLS fingerprint, so this source impersonates a
# browser through curl_cffi instead of shelling out to the ``curl`` binary.
SOOZHU_IMPERSONATE: str = "chrome"
_POST_HEADERS: dict[str, str] = {
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/javascript, */*; q=0.01",
}
_CSRF_PATTERN: re.Pattern[str] = re.compile(r'name="csrfmiddlewaretoken"\s+value="([^"]+)"')
_soozhu_session: ContextVar[AsyncSession | None] = ContextVar("soozhu_session", default=None)
_active_session: AsyncSession | None = None


def _parse_soozhu_date(value: object) -> Date | None:
    """Parse the source's ``YYYY/MM/DD`` (or ISO) date."""
    text = str(value or "").strip().replace("/", "-")
    try:
        return Date.fromisoformat(text)
    except ValueError:
        return None


@asynccontextmanager
async def open_session() -> AsyncGenerator[AsyncSession]:
    """Open one reusable curl_cffi session for the server lifespan."""
    global _active_session
    async with AsyncSession(
        impersonate=SOOZHU_IMPERSONATE,
        timeout=_SOOZHU_TIMEOUT_SECONDS,
        allow_redirects=True,
    ) as raw_session:
        session = cast(AsyncSession, raw_session)
        previous_active = _active_session
        token = _soozhu_session.set(session)
        _active_session = session
        try:
            yield session
        finally:
            _soozhu_session.reset(token)
            if _active_session is session:
                _active_session = previous_active


async def _fetch_with_session(session: AsyncSession, product_spec: HogSpec) -> dict[str, Any]:
    page = await session.get(SOOZHU_URL, referer=SOOZHU_URL)
    page.raise_for_status()
    match = _CSRF_PATTERN.search(page.text)
    if not match:
        raise SourcePayloadError(
            "soozhu.com did not return a CSRF token; the hog-price source "
            "may be blocking requests. Try again later."
        )

    form = {"act": product_spec.query_mode.value, "csrfmiddlewaretoken": match.group(1)}
    if product_spec.indicator_id is not None:
        form["indid"] = str(product_spec.indicator_id)
    response = await session.post(
        SOOZHU_URL,
        data=form,
        headers=_POST_HEADERS,
        referer=SOOZHU_URL,
    )
    response.raise_for_status()
    return _parse_json_payload(response.text)


async def _fetch_soozhu(product_spec: HogSpec) -> dict[str, Any]:
    """GET the page for a CSRF token, then POST the series form.

    The session keeps the cookies between the two calls, which is what the
    ``curl -c/-b`` jar did before. A lifespan-managed session is reused when
    present; standalone callers get a temporary session.
    """
    try:
        shared = _soozhu_session.get() or _active_session
        if shared is not None:
            return await _fetch_with_session(shared, product_spec)
        async with AsyncSession(
            impersonate=SOOZHU_IMPERSONATE,
            timeout=_SOOZHU_TIMEOUT_SECONDS,
            allow_redirects=True,
        ) as session:
            return await _fetch_with_session(session, product_spec)
    except RequestsError as exc:
        raise SourceUnavailableError(f"soozhu.com request failed: {exc}") from exc


def _parse_json_payload(body: str) -> dict[str, Any]:
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise SourcePayloadError(
            "soozhu.com returned a non-JSON hog-price response; the endpoint may have changed."
        ) from exc
    if not isinstance(payload, dict):
        raise SourcePayloadError(
            "soozhu.com returned an unexpected hog-price payload; the endpoint may have changed."
        )
    return payload


def _parse_hog_points(payload: dict[str, Any], product_spec: HogSpec) -> list[HogPoint]:
    """Turn one ``nationlist`` / ``datalist`` payload into sorted daily points."""
    key = "nationlist" if product_spec.query_mode is HogQueryMode.YEAR_TREND else "datalist"
    raw_rows = payload.get(key)
    if not isinstance(raw_rows, list):
        raise SourcePayloadError(
            "soozhu.com returned no hog-price rows; the endpoint may have changed."
        )

    rows: list[HogPoint] = []
    for item in raw_rows:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        day = _parse_soozhu_date(item[0])
        price = parse_float(item[1])
        if day is None or price is None or price <= 0:
            continue
        rows.append(HogPoint(date=day, price=round(price, 2)))
    rows.sort(key=lambda row: row.date)
    return rows


async def fetch_points(product: HogProduct = HogProduct.NATIONAL) -> list[HogPoint]:
    """Fetch one hog-price series; single attempt, parsed into points."""
    product = HogProduct(product)
    product_spec = HOG_PRODUCTS[product]
    return _parse_hog_points(await _fetch_soozhu(product_spec), product_spec)


SOURCE_KEY: str = "soozhu"
SOURCE_NAME: str = "搜猪网 soozhu.com"
