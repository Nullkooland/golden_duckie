"""The architecture in one place: adapters, contracts and fallback order.

These tests intentionally pin the split requested for ``astock_data``:
``sources/`` contains only provider adapters, the K-line payload contract lives
in ``contracts.py``, and the fallback order lives in the orchestrators.
"""

import ast
from pathlib import Path

from golden_duckie.astock_data import kline, market, metal, oil, quote, sources
from golden_duckie.astock_data.contracts import KlinePayload
from golden_duckie.astock_data.sources import east_money, tencent, yahoo
from golden_duckie.core.types import Adjust, MarketType, Period, SecID


def test_sources_package_contains_only_provider_adapters() -> None:
    names = {
        path.name for path in Path(sources.__file__).parent.iterdir() if path.name != "__pycache__"
    }
    assert names == {
        "__init__.py",
        "china_bond.py",
        "cnal.py",
        "cni.py",
        "cninfo.py",
        "csi.py",
        "east_money",
        "jsl.py",
        "sge.py",
        "shengyishe.py",
        "sina",
        "soozhu.py",
        "tencent",
        "ths",
        "yahoo",
    }


def test_non_east_money_sources_do_not_mention_other_providers_or_fallback() -> None:
    source_dir = Path(sources.__file__).parent
    forbidden = ("eastmoney", "east money", "push2", "fallback")
    for path in source_dir.rglob("*.py"):
        if "__pycache__" in path.parts or path.name == "__init__.py" or "east_money" in path.parts:
            continue
        text = path.read_text(encoding="utf-8").lower()
        for term in forbidden:
            assert term not in text, (path.name, term)


def test_kline_payload_contract_keys() -> None:
    assert KlinePayload.__required_keys__ == frozenset(
        ["symbol_code", "name", "bars", "source", "estimated_amount"]
    )


def test_kline_source_order() -> None:
    assert [source.name for source in kline._kline_sources()] == [
        "sge",
        "ths",
        "sina",
        "east_money",
        "tencent",
        "csi",
        "cni",
        "sina-futures",
        "yahoo",
        "daily-resample",
    ]


def test_quote_source_order() -> None:
    assert [source.name for source in quote._quote_sources()] == [
        "ths",
        "tencent",
        "east_money",
        "sina",
        "sina-futures",
        "yahoo",
    ]


def test_sina_supports_skips_individual_unadjusted_daily() -> None:
    assert not kline._sina_supports(SecID(MarketType.SH, "600941"), Period.DAILY, Adjust.NONE)
    assert not kline._sina_supports(SecID(MarketType.SZ, "300383"), Period.DAILY, Adjust.NONE)
    assert kline._sina_supports(SecID(MarketType.SH, "000300"), Period.DAILY, Adjust.NONE)


def test_source_labels_are_owned_by_the_adapters() -> None:
    assert east_money.SOURCE_KEY == "east_money"
    assert east_money.SPOT_METAL_SOURCE == "长江有色均价"
    assert east_money.SNAPSHOT_SOURCE.startswith(east_money.SOURCE_NAME)
    assert east_money.OIL_SOURCE.startswith(east_money.SOURCE_NAME)
    assert tencent.SOURCE_KEY == "tencent"
    assert tencent.SOURCE_NAME == "腾讯行情"
    assert yahoo.SOURCE_KEY == "yahoo"
    assert yahoo.SOURCE_NAME == "Yahoo Finance"
    assert east_money.fund.FUND_SOURCE_KEY == "fund"


def test_orchestrators_do_not_define_source_labels() -> None:
    for module in (metal, oil, market):
        assert not [name for name in vars(module) if name.startswith("_SOURCE_")]


def test_csi_index_kline_hint_names_the_etf_workaround() -> None:
    hint = kline._kline_hint(SecID(MarketType.CSI, "930955"), Period.DAILY)
    assert "1.510880" in hint


def test_source_adapters_are_strictly_single_provider() -> None:
    source_dir = Path(sources.__file__).parent
    offenders: list[tuple[str, int]] = []
    for path in sorted(source_dir.rglob("*.py")):
        if "__pycache__" in path.parts or path.name == "__init__.py":
            continue
        provider_dir = path.parent != source_dir
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if (
                    node.module is not None
                    and node.module.startswith("golden_duckie.astock_data.sources")
                ) or (node.level and (not provider_dir or node.level > 1)):
                    offenders.append((str(path.relative_to(source_dir)), node.lineno))
            elif isinstance(node, ast.Import) and any(
                alias.name.startswith("golden_duckie.astock_data.sources") for alias in node.names
            ):
                offenders.append((str(path.relative_to(source_dir)), node.lineno))
    assert offenders == []


def test_mcp_servers_and_other_layers_do_not_import_sources_directly() -> None:
    root = Path(__file__).resolve().parents[3]
    candidates = list((root / ".agents/skills").glob("*/scripts/server.py"))
    for package in ("astock_analysis", "portfolio"):
        candidates.extend(
            path
            for path in (root / "tools/golden_duckie/src/golden_duckie" / package).rglob("*.py")
            if "__pycache__" not in path.parts
        )
    offenders = [
        path
        for path in candidates
        if "golden_duckie.astock_data.sources" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_market_snapshot_includes_brent() -> None:
    from golden_duckie.astock_data.models import SnapshotCategory

    brent = [
        entry
        for entry in market.SNAPSHOT_INSTRUMENTS
        if entry.secid == SecID(MarketType.ICE, "B00Y")
    ]
    assert len(brent) == 1
    assert brent[0].category is SnapshotCategory.STRATEGY
    assert brent[0].unit == "美元/桶"
    hits = market.search_entries("布伦特", 5)
    assert [hit.secid for hit in hits] == [SecID(MarketType.ICE, "B00Y")]
