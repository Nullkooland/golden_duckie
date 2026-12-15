"""polars_mcp MCP server (stdio transport).

This file is the whole MCP surface: tool names, titles, annotations, schema
constraints, the error/result adapter and the transport bootstrap. The domain
code lives in the sibling ``polars_mcp`` package, so this server is standalone
and does not import the ``golden_duckie`` data-plane package.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from polars_mcp.catalog import browse_api, get_docstring, search_api, warm_catalog
from polars_mcp.guides import load_guide
from polars_mcp.mcp_adapter import (
    LOCAL_READ_ONLY,
    JsonInteger,
    configure_stdio_logging,
    make_tool_adapter,
)
from polars_mcp.models import (
    MAX_NUM_BROWSE_RESULTS,
    MAX_NUM_SEARCH_RESULTS,
    BrowseResponse,
    DocstringResponse,
    GuideResponse,
    ResponseFormat,
    SearchResponse,
)
from polars_mcp.settings import get_settings
from pydantic import Field

log = logging.getLogger("polars_mcp")

INSTRUCTIONS = (
    "Polars API reference and conceptual guides for the installed Polars version. "
    "Use polars_search_api to find functions/methods by keyword, polars_browse_api to "
    "list all methods in a class or accessor namespace, polars_get_docstring for "
    "the exact signature and full documentation, and polars_get_guide for task "
    "guides. Prefer these tools over guessing signatures from memory."
)


@asynccontextmanager
async def _lifespan(_app: MCPServer) -> AsyncGenerator[None]:
    """Warm the API catalog once for the whole server lifetime."""
    await asyncio.to_thread(warm_catalog)
    yield


server = MCPServer(
    name="polars_mcp",
    title="Polars API reference",
    version="1.0.0",
    instructions=INSTRUCTIONS,
    lifespan=_lifespan,
)


tool = make_tool_adapter(server, log).tool


# ---- tools -----------------------------------------------------------------


@tool(
    title="Polars conceptual guide",
    description=(
        "Get a conceptual guide about Polars usage patterns from the skill's "
        "reference files: expression contexts, the expression system, lazy "
        "evaluation, pandas-to-Polars translation, insight recipes, memory and "
        "streaming, SQL, or Polars Nanook."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def polars_get_guide(
    guide: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                "Which guide to retrieve. One of: contexts, expressions, "
                "insight-recipes, lazy-api, memory, nanook, pandas-to-polars, sql."
            ),
        ),
    ],
) -> GuideResponse:
    settings = get_settings()
    return await asyncio.to_thread(load_guide, guide, settings.max_num_output_chars)


@tool(
    title="Search the Polars API",
    description=(
        "Search the installed Polars API for functions, methods, classes and "
        "accessor namespace methods. Results are ranked, grouped by class/"
        "namespace, and include signatures plus short descriptions; use "
        "polars_get_docstring for the full documentation of a hit."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def polars_search_api(
    query: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                'Search terms, e.g. "filter", "string contains", "group_by". '
                "Multi-word queries match any term (OR logic)."
            ),
        ),
    ],
    limit: Annotated[
        JsonInteger,
        Field(
            ge=1, le=MAX_NUM_SEARCH_RESULTS, description="Maximum results to return (default 20)."
        ),
    ] = 20,
    class_filter: Annotated[
        str | None,
        Field(
            description=(
                'Limit to one class: "DataFrame", "LazyFrame", "Expr", or "Series". '
                "Omit to search everything."
            )
        ),
    ] = None,
    namespace_filter: Annotated[
        str | None,
        Field(
            description=(
                "Limit to one accessor namespace, e.g. str, dt, list, arr, cat, "
                "struct, bin, name, meta, map, or ext."
            )
        ),
    ] = None,
    response_format: Annotated[
        ResponseFormat,
        Field(description='"markdown" (default) or "json".'),
    ] = ResponseFormat.MARKDOWN,
) -> SearchResponse:
    settings = get_settings()
    return await asyncio.to_thread(
        search_api,
        query=query,
        limit=limit,
        class_filter=class_filter,
        namespace_filter=namespace_filter,
        response_format=response_format,
        max_num_chars=settings.max_num_output_chars,
    )


@tool(
    title="Browse the Polars API",
    description=(
        "Browse all methods in a class or accessor namespace, list top-level "
        "functions, or enumerate every available namespace. Use this to explore "
        "the installed Polars API without searching."
    ),
    annotations=LOCAL_READ_ONLY,
)
async def polars_browse_api(
    category: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                'What to browse: "DataFrame", "LazyFrame", "Expr", "Series", '
                '"Expr.str" / "Expr.dt" / "Expr.list" (class namespace), '
                '"functions", or "namespaces".'
            ),
        ),
    ],
    limit: Annotated[
        JsonInteger,
        Field(ge=1, le=MAX_NUM_BROWSE_RESULTS, description="Maximum methods to show (default 50)."),
    ] = 50,
) -> BrowseResponse:
    settings = get_settings()
    return await asyncio.to_thread(
        browse_api,
        category=category,
        limit=limit,
        max_num_chars=settings.max_num_output_chars,
    )


@tool(
    title="Get a Polars API docstring",
    description=(
        "Get the complete documentation for one Polars API element, including "
        "its exact signature, full docstring, and related methods. Accepts names "
        'like "DataFrame.filter", "Expr.str.contains", "pl.col", or "col".'
    ),
    annotations=LOCAL_READ_ONLY,
)
async def polars_get_docstring(
    name: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                "Full API name like 'DataFrame.filter', 'Expr.str.contains', "
                "'col'. Leading 'polars.' or 'pl.' prefixes are accepted."
            ),
        ),
    ],
    response_format: Annotated[
        ResponseFormat,
        Field(description='"markdown" (default) or "json".'),
    ] = ResponseFormat.MARKDOWN,
) -> DocstringResponse:
    settings = get_settings()
    return await asyncio.to_thread(
        get_docstring,
        name=name,
        response_format=response_format,
        max_num_chars=settings.max_num_output_chars,
    )


def run() -> None:
    """Serve polars_mcp over stdio."""
    configure_stdio_logging()
    server.run("stdio")


if __name__ == "__main__":
    run()
