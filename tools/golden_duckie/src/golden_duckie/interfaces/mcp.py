"""Shared MCP interface adapter for the golden_duckie business servers.

The MCP framework belongs at the interface edge. This module owns the common
tool registration, result payload conversion, error mapping, operation timeout,
logging configuration and stdio bootstrap so the business packages and the
individual server scripts do not duplicate them.
"""

import asyncio
import functools
import json
import logging
import math
import sys
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Annotated, override
from uuid import uuid4

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BeforeValidator

from golden_duckie.core.config import get_settings
from golden_duckie.core.errors import GoldenDuckieError, InvalidInputError
from golden_duckie.core.http import HttpState, open_http_state
from golden_duckie.core.serialize import serialize_payload

READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True)
"""Reads remote data; nothing is modified."""

LOCAL_READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False)
"""Reads only local files or local storage."""

_request_id: ContextVar[str | None] = ContextVar("golden_duckie_mcp_request_id", default=None)
_stdio_handler: logging.Handler | None = None


def _coerce_json_number(value: object) -> float:
    if isinstance(value, bool):
        raise ValueError("must be a JSON number, not a boolean")
    if not isinstance(value, (int, float)):
        raise ValueError("must be a JSON number")
    if not math.isfinite(value):
        raise ValueError("must be a finite JSON number")
    return float(value)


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


JsonNumber = Annotated[float, BeforeValidator(_coerce_json_number)]
JsonInteger = Annotated[int, BeforeValidator(_coerce_json_integer)]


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


WRITE_LOCAL = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)
"""Writes local files, additively and idempotently."""


@asynccontextmanager
async def http_state_lifespan(_app: MCPServer) -> AsyncGenerator[HttpState]:
    """Give one server process a pooled HTTP client and HTTP state."""
    async with open_http_state() as state:
        yield state


def tool_payload(model: object) -> CallToolResult:
    """Keep markdown in the text channel and the payload structured.

    Letting the SDK serialise the dataclass would put the whole payload in the
    text channel as well, doubling the tokens of every call.
    """
    data = json.loads(serialize_payload(model))
    text = data.get("markdown") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=data,
    )


class McpToolAdapter:
    """Register tools with the shared error mapping and result conversion."""

    def __init__(
        self,
        server: MCPServer,
        log: logging.Logger,
        *,
        error_types: tuple[type[Exception], ...] = (GoldenDuckieError,),
    ) -> None:
        self._server = server
        self._log = log
        self._error_types = error_types
        if not any(isinstance(filter_, _RequestIdFilter) for filter_ in log.filters):
            log.addFilter(_RequestIdFilter())

    def tool[**P, R](
        self,
        *,
        title: str,
        description: str,
        annotations: ToolAnnotations = READ_ONLY,
    ) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[CallToolResult]]]:
        """Register a tool with timeout, error mapping and payload conversion.

        functools.wraps keeps the original signature and annotations visible to
        the SDK, so inputSchema/outputSchema are derived from the real parameter
        and return types.
        """

        def decorator(
            tool_function: Callable[P, Awaitable[R]],
        ) -> Callable[P, Awaitable[CallToolResult]]:
            function_name = getattr(tool_function, "__name__", type(tool_function).__name__)

            @functools.wraps(tool_function)
            async def wrapper(*args: P.args, **kwargs: P.kwargs) -> CallToolResult:
                request_id = uuid4().hex[:12]
                started = time.perf_counter()
                timeout_seconds = get_settings().operation_timeout_seconds
                token = _request_id.set(request_id)

                def elapsed_ms() -> float:
                    return (time.perf_counter() - started) * 1000

                try:
                    async with asyncio.timeout(timeout_seconds):
                        payload = tool_payload(await tool_function(*args, **kwargs))
                except ToolError:
                    self._log.info(
                        "tool %s failed outcome=tool_error duration_ms=%.1f",
                        function_name,
                        elapsed_ms(),
                    )
                    raise
                except TimeoutError as exc:
                    self._log.warning(
                        "tool %s timed out outcome=timeout duration_ms=%.1f timeout_seconds=%g",
                        function_name,
                        elapsed_ms(),
                        timeout_seconds,
                    )
                    raise ToolError(
                        f"{function_name} timed out after {timeout_seconds:g}s"
                    ) from exc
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
                except self._error_types as exc:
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
                    # The SDK replaces a crash message with a bare "Error executing
                    # tool X", so hand the model the type and text here; the full
                    # traceback still goes to the server log.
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


def serve_stdio(server: MCPServer) -> None:
    """Configure stderr logging and serve one MCP server over stdio."""
    configure_stdio_logging()
    server.run("stdio")


__all__ = [
    "LOCAL_READ_ONLY",
    "READ_ONLY",
    "WRITE_LOCAL",
    "JsonInteger",
    "JsonNumber",
    "McpToolAdapter",
    "configure_stdio_logging",
    "http_state_lifespan",
    "serve_stdio",
    "tool_payload",
]
