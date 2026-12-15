"""Guard explicit error classification at the data/domain boundary."""

import asyncio
from datetime import date
from typing import Any, cast

import pytest

from golden_duckie.astock_data import oil
from golden_duckie.astock_data.sources import china_bond
from golden_duckie.core.errors import InvalidInputError, SourcePayloadError


def test_invalid_oil_key_raises_invalid_input_error() -> None:
    async def call() -> None:
        await oil.get_quotes(cast(Any, ["not-an-oil"]))

    with pytest.raises(InvalidInputError, match="unknown oil"):
        asyncio.run(call())


def test_missing_upstream_table_is_a_payload_error() -> None:
    with pytest.raises(SourcePayloadError, match="yield table"):
        china_bond._parse_china_bond_html(
            "<html><body>no table here</body></html>",
            start=date(2026, 12, 1),
            end=date(2026, 12, 31),
        )
