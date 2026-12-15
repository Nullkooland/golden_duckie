"""CNINFO org-id resolution fallback and cache behavior."""

import asyncio

import pytest

from golden_duckie.astock_data.sources import cninfo
from golden_duckie.core.errors import SourceUnavailableError
from golden_duckie.core.types import MarketType, SecID


def test_org_map_failure_uses_legacy_id_without_poisoning_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cninfo, "_ORG_CACHE", None)
    num_attempts = 0

    async def failing_get_json(*args: object, **kwargs: object) -> dict[str, object]:
        nonlocal num_attempts
        num_attempts += 1
        raise SourceUnavailableError("offline")

    monkeypatch.setattr(cninfo, "get_json", failing_get_json)
    secid = SecID(MarketType.SH, "600096")
    assert asyncio.run(cninfo.resolve_org_id(secid)) == "gssh0600096"
    assert cninfo._ORG_CACHE is None
    assert asyncio.run(cninfo.resolve_org_id(secid)) == "gssh0600096"
    assert num_attempts == 2


def test_org_map_success_caches_org_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cninfo, "_ORG_CACHE", None)
    calls = 0

    async def successful_get_json(*args: object, **kwargs: object) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"stockList": [{"code": "600096", "orgId": "9900001234"}]}

    monkeypatch.setattr(cninfo, "get_json", successful_get_json)
    secid = SecID(MarketType.SH, "600096")
    assert asyncio.run(cninfo.resolve_org_id(secid)) == "9900001234"
    assert asyncio.run(cninfo.resolve_org_id(secid)) == "9900001234"
    assert calls == 1
    assert asyncio.run(cninfo.resolve_org_id(SecID(MarketType.SH, "600000"))) == "gssh0600000"
    monkeypatch.setattr(cninfo, "_ORG_CACHE", None)
