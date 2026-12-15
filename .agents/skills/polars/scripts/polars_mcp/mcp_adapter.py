"""MCP adapter helpers for the standalone polars_mcp server."""

import functools
import json
import logging
import math
import sys
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from typing import Annotated, override
from uuid import uuid4

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BeforeValidator

from .errors import InvalidInputError, PolarsMcpError
from .settings import get_settings

READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False)
"""Reads local reference files and introspects the installed Polars package."""
LOCAL_READ_ONLY = READ_ONLY

_request_id: ContextVar[str | None] = ContextVar("polars_mcp_request_id", default=None)


def _coerce_json_integer(value: object) -> int:
    if isinstance(value, bool):
        raise ValueError("must be a JSON integer, not a boolean")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("must be a finite JSON number")
        if value.is_integer():
            return int(value)
        raise ValueError("must be a JSON integer")
    raise ValueError("must be a JSON integer")


JsonInteger = Annotated[int, BeforeValidator(_coerce_json_integer)]
_stdio_handler: logging.Handler | None = None


class _RequestIdFilter(logging.Filter):
    """Add the active MCP request id to every log record."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id.get() or "-"
        return True


class _JsonFormatter(logging.Formatter):
    """Render one log record as a single-line JSON object."""

    @override
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        if isinstance(record.exc_info, tuple):
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info is not None and record.stack_info != "":
            payload["stack"] = self.formatStack(record.stack_info)
        return json.dumps(payload, ensure_ascii=False)


def _json_default(value: object) -> str:
    return str(value)


def tool_payload(model: object) -> CallToolResult:
    """Keep the rendered report in content and the payload structured."""
    data = asdict(model) if is_dataclass(model) and not isinstance(model, type) else model
    text = data.get("markdown") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text:
        text = json.dumps(
            data,
            ensure_ascii=False,
            separators=(",", ":"),
            default=_json_default,
        )
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=data,
    )


class McpToolAdapter:
    """Register tools with the shared error mapping and result conversion."""

    def __init__(self, server: MCPServer, log: logging.Logger) -> None:
        self._server = server
        self._log = log
        if not any(isinstance(filter_, _RequestIdFilter) for filter_ in log.filters):
            log.addFilter(_RequestIdFilter())

    def tool[**P, R](
        self,
        *,
        title: str,
        description: str,
        annotations: ToolAnnotations = READ_ONLY,
    ) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[CallToolResult]]]:
        def decorator(
            tool_function: Callable[P, Awaitable[R]],
        ) -> Callable[P, Awaitable[CallToolResult]]:
            function_name = getattr(tool_function, "__name__", type(tool_function).__name__)

            @functools.wraps(tool_function)
            async def wrapper(*args: P.args, **kwargs: P.kwargs) -> CallToolResult:
                request_id = uuid4().hex[:12]
                started = time.perf_counter()
                token = _request_id.set(request_id)

                def elapsed_ms() -> float:
                    return (time.perf_counter() - started) * 1000

                try:
                    payload = tool_payload(await tool_function(*args, **kwargs))
                except ToolError:
                    self._log.info(
                        "tool %s failed outcome=tool_error duration_ms=%.1f",
                        function_name,
                        elapsed_ms(),
                    )
                    raise
                except InvalidInputError as exc:
                    self._log.info(
                        "tool %s rejected input outcome=invalid_input duration_ms=%.1f "
                        "error_type=%s message=%s",
                        function_name,
                        elapsed_ms(),
                        type(exc).__name__,
                        exc,
                    )
                    raise ToolError(str(exc)) from exc
                except PolarsMcpError as exc:
                    self._log.warning(
                        "tool %s failed outcome=domain_error duration_ms=%.1f error_type=%s "
                        "message=%s",
                        function_name,
                        elapsed_ms(),
                        type(exc).__name__,
                        exc,
                    )
                    raise ToolError(str(exc)) from exc
                except Exception as exc:
                    self._log.exception(
                        "tool %s crashed outcome=internal_error duration_ms=%.1f",
                        function_name,
                        elapsed_ms(),
                    )
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    raise ToolError(f"internal error: {detail}") from exc
                else:
                    self._log.info(
                        "tool %s completed outcome=ok duration_ms=%.1f",
                        function_name,
                        elapsed_ms(),
                    )
                    return payload
                finally:
                    _request_id.reset(token)

            return self._server.tool(
                name=function_name,
                title=title,
                description=description,
                annotations=annotations,
            )(wrapper)

        return decorator


def make_tool_adapter(server: MCPServer, log: logging.Logger) -> McpToolAdapter:
    return McpToolAdapter(server, log)


def configure_stdio_logging() -> None:
    """Log to stderr; stdout is the MCP protocol channel and must stay clean."""
    global _stdio_handler
    settings = get_settings()
    root = logging.getLogger()
    root.setLevel(settings.log_level)
    if not root.handlers:
        root.addHandler(logging.StreamHandler(sys.stderr))
    _stdio_handler = root.handlers[0]
    formatter: logging.Formatter
    if settings.log_format == "json":
        formatter = _JsonFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s request_id=%(request_id)s %(message)s"
        )
    for handler in root.handlers:
        handler.setFormatter(formatter)
        if not any(isinstance(filter_, _RequestIdFilter) for filter_ in handler.filters):
            handler.addFilter(_RequestIdFilter())
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


__all__ = [
    "LOCAL_READ_ONLY",
    "READ_ONLY",
    "JsonInteger",
    "configure_stdio_logging",
    "make_tool_adapter",
    "tool_payload",
]
