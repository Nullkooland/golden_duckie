"""Error mapping, structured errors and MCP boundary logging regression checks."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta as TimeDelta
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from golden_duckie.astock_data import analysis_inputs
from golden_duckie.astock_data.fallback import FallbackSource, run_fallback
from golden_duckie.astock_data.models import HKValuation
from golden_duckie.astock_data.sources.sina import quotes as sina_quotes
from golden_duckie.core.config import Settings
from golden_duckie.core.errors import (
    HostCoolingDownError,
    InvalidInputError,
    SourcePayloadError,
    SourceUnavailableError,
    StorageError,
)
from golden_duckie.core.parse import get_now_cn
from golden_duckie.core.types import MarketType, SecID
from golden_duckie.interfaces import mcp as mcp_interface
from golden_duckie.interfaces.mcp import _JsonFormatter

_ToolFn = Callable[..., Awaitable[object]]


@dataclass
class _Payload:
    ok: bool = True


class _FakeServer:
    def __init__(self) -> None:
        self.wrappers: dict[str, _ToolFn] = {}

    def tool(
        self,
        *,
        name: str,
        title: str,
        description: str,
        annotations: object = None,
    ) -> Callable[[_ToolFn], _ToolFn]:
        del title, description, annotations

        def decorator(function: _ToolFn) -> _ToolFn:
            self.wrappers[name] = function
            return function

        return decorator


def _make_adapter(
    log: logging.Logger,
) -> tuple[_FakeServer, mcp_interface.McpToolAdapter]:
    fake_server = _FakeServer()
    adapter = mcp_interface.McpToolAdapter(cast(MCPServer, fake_server), log)
    return fake_server, adapter


def _fake_settings() -> Settings:
    return Settings(operation_timeout_seconds=0.01)


def test_adapter_logs_success_with_request_id(caplog: pytest.LogCaptureFixture) -> None:
    log = logging.getLogger("test.mcp.success")
    fake_server, adapter = _make_adapter(log)

    @adapter.tool(title="Sample", description="Sample tool")
    async def sample_tool() -> _Payload:
        return _Payload()

    with caplog.at_level(logging.INFO, logger=log.name):
        asyncio.run(fake_server.wrappers["sample_tool"]())
    records = [record for record in caplog.records if record.name == log.name]
    finished = next(record for record in records if "outcome=ok" in record.message)
    assert "duration_ms=" in finished.message
    assert getattr(finished, "request_id", "-") != "-"


def test_adapter_maps_expected_errors_and_logs_outcome(
    caplog: pytest.LogCaptureFixture,
) -> None:
    log = logging.getLogger("test.mcp.errors")
    fake_server, adapter = _make_adapter(log)

    @adapter.tool(title="Invalid", description="Invalid input")
    async def invalid_tool() -> _Payload:
        raise InvalidInputError("bad input")

    @adapter.tool(title="Domain", description="Domain failure")
    async def domain_tool() -> _Payload:
        raise SourceUnavailableError("upstream down")

    with (
        caplog.at_level(logging.INFO, logger=log.name),
        pytest.raises(ToolError, match="bad input"),
    ):
        asyncio.run(fake_server.wrappers["invalid_tool"]())
    with (
        caplog.at_level(logging.INFO, logger=log.name),
        pytest.raises(ToolError, match="upstream down"),
    ):
        asyncio.run(fake_server.wrappers["domain_tool"]())

    records = [record for record in caplog.records if record.name == log.name]
    assert any("outcome=invalid_input" in record.message for record in records)
    assert any("outcome=domain_error" in record.message for record in records)
    assert all(getattr(record, "request_id", "-") != "-" for record in records)


def test_adapter_logs_timeout(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    log = logging.getLogger("test.mcp.timeout")
    fake_server, adapter = _make_adapter(log)
    monkeypatch.setattr(mcp_interface, "get_settings", _fake_settings)

    @adapter.tool(title="Slow", description="Slow tool")
    async def slow_tool() -> _Payload:
        await asyncio.sleep(0.05)
        return _Payload()

    with (
        caplog.at_level(logging.INFO, logger=log.name),
        pytest.raises(ToolError, match="timed out"),
    ):
        asyncio.run(fake_server.wrappers["slow_tool"]())
    records = [record for record in caplog.records if record.name == log.name]
    assert any("outcome=timeout" in record.message for record in records)


def test_adapter_does_not_swallow_programming_value_errors() -> None:
    log = logging.getLogger("test.mcp.bug")
    fake_server, adapter = _make_adapter(log)

    @adapter.tool(title="Bug", description="Programming bug")
    async def buggy_tool() -> _Payload:
        raise ValueError("internal bug")

    with pytest.raises(ToolError, match="internal error: ValueError: internal bug"):
        asyncio.run(fake_server.wrappers["buggy_tool"]())


def test_fallback_preserves_payload_error_classification() -> None:
    async def payload_failure() -> None:
        raise SourcePayloadError("schema changed")

    async def backup_failure() -> None:
        raise SourcePayloadError("also malformed")

    with pytest.raises(SourcePayloadError, match="schema changed"):
        asyncio.run(
            run_fallback(
                [
                    FallbackSource("primary", payload_failure, primary=True),
                    FallbackSource("backup", backup_failure),
                ],
                context="test",
                build_error=lambda detail: detail,
            )
        )


def test_fallback_keeps_last_failure_as_cause() -> None:
    async def primary() -> None:
        raise SourceUnavailableError("primary down")

    async def backup() -> None:
        raise SourceUnavailableError("backup down")

    with pytest.raises(SourceUnavailableError) as caught:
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
    assert isinstance(caught.value.__cause__, SourceUnavailableError)
    assert "primary down" in str(caught.value.__cause__)


def test_json_formatter_outputs_structured_fields() -> None:
    record = logging.LogRecord(
        "test.logger",
        logging.WARNING,
        __file__,
        1,
        "event=%s",
        ("fallback",),
        None,
    )
    record.request_id = "req123"
    payload = json.loads(_JsonFormatter().format(record))
    assert payload["level"] == "WARNING"
    assert payload["logger"] == "test.logger"
    assert payload["request_id"] == "req123"
    assert payload["message"] == "event=fallback"
    assert "timestamp" in payload


def test_structured_error_attributes() -> None:
    cool = HostCoolingDownError("cooling", source="example.test", retry_after=12.0)
    assert cool.source == "example.test"
    assert cool.retry_after == 12.0
    status = SourceUnavailableError("status", source="example.test", status_code=503)
    assert status.status_code == 503
    storage = StorageError("write failed", path=Path("/tmp/data.parquet"))
    assert storage.path == Path("/tmp/data.parquet")


def test_sina_short_quote_payload_is_payload_error() -> None:
    with pytest.raises(SourcePayloadError, match="32 fields"):
        sina_quotes.build_quote(SecID(MarketType.SH, "600000"), ["only"])


def test_safe_hk_valuation_marks_stale_stored_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored = cast(HKValuation, object())

    async def fail_fetch(secid: SecID) -> HKValuation:
        del secid
        raise SourceUnavailableError("offline")

    monkeypatch.setattr(
        analysis_inputs.hk_valuation_storage,
        "load_entry",
        lambda _secid: SimpleNamespace(updated_at=get_now_cn() - TimeDelta(days=1)),
    )
    monkeypatch.setattr(
        analysis_inputs.hk_valuation_storage,
        "load_hk_valuation",
        lambda _secid: stored,
    )
    monkeypatch.setattr(analysis_inputs, "fetch_hk_valuation", fail_fetch)
    value, stale = asyncio.run(
        analysis_inputs.safe_hk_valuation(SecID(MarketType.HK_STOCK, "00700"))
    )
    assert value is stored
    assert stale is True
