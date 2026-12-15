"""SecIDs are explicit: no bare codes, prefixes, names or market guessing."""

import json
from typing import Any, cast

import pytest
from pydantic import TypeAdapter, ValidationError

from golden_duckie.astock_data.identifiers import parse_secid
from golden_duckie.astock_data.models import SearchHit, SearchKind
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.serialize import serialize_payload
from golden_duckie.core.types import MarketType, SecID


def test_market_type_numbers_match_east_money_api() -> None:
    assert (
        int(MarketType.SZ),
        int(MarketType.SH),
        int(MarketType.CSI),
        int(MarketType.HK_STOCK),
        int(MarketType.SGE),
        int(MarketType.OTC_FUND),
    ) == (0, 1, 2, 116, 118, 150)


def test_secid_is_a_market_and_code_value_object() -> None:
    secid = SecID(MarketType.SH, "600519")
    assert secid.market is MarketType.SH
    assert secid.code == "600519"
    assert str(secid) == "1.600519"
    assert SecID(MarketType.SZ, "000001") < secid
    with pytest.raises(TypeError, match="MarketType"):
        SecID(cast(Any, 1), "600519")
    with pytest.raises(ValueError, match="code"):
        SecID(MarketType.SH, "bad.code")


def test_secid_pydantic_boundary_uses_east_money_strings() -> None:
    adapter = TypeAdapter(SecID)
    assert adapter.json_schema()["type"] == "string"
    assert adapter.validate_python("122.xau") == SecID(MarketType.GLOBAL_SPOT, "XAU")
    with pytest.raises(ValidationError):
        adapter.validate_python("600519")


def test_serialize_payload_renders_secid_as_wire_string() -> None:
    payload = json.loads(
        serialize_payload(
            SearchHit(
                name="贵州茅台",
                pinyin=None,
                market_label="AStock",
                kind=SearchKind.A_STOCK,
                secid=SecID(MarketType.SH, "600519"),
            )
        )
    )
    assert payload["secid"] == "1.600519"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.600519", "1.600519"),
        ("0.000001", "0.000001"),
        ("0.300750", "0.300750"),
        ("1.000300", "1.000300"),
        ("2.930955", "2.930955"),
        ("90.BK0478", "90.BK0478"),
        ("90.bk0478", "90.BK0478"),
        ("122.xau", "122.XAU"),
        ("118.shau", "118.SHAU"),
        ("142.scm", "142.scm"),
        ("  1.601899 ", "1.601899"),
    ],
)
def test_get_secid_accepts_only_explicit_secids(raw: str, expected: str) -> None:
    assert str(parse_secid(raw)) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "600519",
        "000001",
        "000300",
        "60051",
        "sh600519",
        "sz000001",
        "bj920819",
        "bk0478",
        "BK0478",
        "1.60 0519",
        "abc",
    ],
)
def test_get_secid_rejects_bare_codes_prefixes_and_names(raw: str) -> None:
    with pytest.raises(InvalidInputError, match="secid"):
        parse_secid(raw)


def test_stock_code_only_accepts_explicit_a_share_secids() -> None:
    assert SecID(MarketType.SH, "600519").to_stock_code() == "600519"
    assert SecID(MarketType.SZ, "000001").to_stock_code() == "000001"
    with pytest.raises(InvalidInputError, match="invalid secid"):
        parse_secid("600519")
    with pytest.raises(InvalidInputError, match="not an A-share stock secid"):
        SecID(MarketType.GLOBAL_SPOT, "XAU").to_stock_code()


def test_board_secid_is_a_board_not_a_quote_instrument() -> None:
    assert parse_secid("90.BK0478").is_board is True
    assert SecID(MarketType.SH, "600519").is_board is False
    with pytest.raises(InvalidInputError):
        parse_secid("BK0478")
