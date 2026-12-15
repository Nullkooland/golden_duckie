"""web_search MCP server (stdio transport).

This file is the whole MCP surface: tool names, titles, annotations, schema
constraints, the error/result adapter and the transport bootstrap. The domain
implementation lives in ``golden_duckie.core.web_search``.
"""

import logging
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from golden_duckie.core.web_search import (
    FetchResponse,
    Recency,
    SearchResponse,
    get_client,
    validate_query,
    validate_url,
)
from golden_duckie.interfaces.mcp import (
    READ_ONLY,
    JsonInteger,
    McpToolAdapter,
    http_state_lifespan,
    serve_stdio,
)

log = logging.getLogger("web_search")

INSTRUCTIONS = (
    "Web search and page fetching backed by DeepSeek's own search engine. "
    "Use web_search_pages to look up current information and web_fetch_page to read a "
    "specific URL as Markdown. Results are ranked: rerank_score >= 1.5 is high "
    "quality and authority >= 3 is highly authoritative. Pass need_content=true "
    "only when you need page text; content is truncated to protect your context. "
    "Queries over 128 characters are trimmed automatically with filters kept."
)

server = MCPServer(
    name="web_search",
    title="Web search and fetch",
    version="1.0.0",
    instructions=INSTRUCTIONS,
    lifespan=http_state_lifespan,
)


tool = McpToolAdapter(server, log).tool


# ---- tools -----------------------------------------------------------------


@tool(
    title="Search the web",
    description=(
        "Search with DeepSeek's engine and return ranked results with title, "
        "url, snippet, long summary, publication date, authority (0-4) and "
        "rerank_score (0-3). Page content is opt-in and truncated per result. "
        "Supports query operators, structured domain/language/recency filters, "
        "original question ranking and localization. Queries longer than 128 "
        "characters are trimmed automatically (filters kept) and the removal is reported."
    ),
    annotations=READ_ONLY,
)
async def web_search_pages(
    query: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                'Search query; must not be blank. Supports operators: "exact phrase", '
                '-word, -"phrase", site:a.com OR site:b.com, -site:c.com, lang:en,zh, '
                "after:2025-01-01, before:2026-06-01. Queries are capped at 128 chars "
                "including operators; longer text is trimmed automatically and the "
                "removal is reported — do not pre-shorten."
            ),
        ),
    ],
    max_num_results: Annotated[
        JsonInteger, Field(ge=1, le=50, description="Maximum number of results.")
    ] = 10,
    need_content: Annotated[
        bool,
        Field(
            description=(
                "Fetch and include page text for each result (up to 4,000 chars "
                "per result in the report, truncation reported)."
            )
        ),
    ] = False,
    original_question: Annotated[
        str | None,
        Field(
            description=(
                "Original question, helps the engine rank results; values over "
                "128 chars are cut and the cut is reported."
            )
        ),
    ] = None,
    localization: Annotated[
        str | None,
        Field(
            max_length=45,
            description=(
                "IPv4/IPv6 address used to prefer localised results, e.g. "
                "203.0.113.7. Omit to let the engine choose; this is not a "
                "locale tag such as zh-CN."
            ),
        ),
    ] = None,
    allowed_domains: Annotated[
        list[str] | None,
        Field(
            description=(
                "Restrict results to these domains (compiled into site: OR site:). "
                "Counts toward the 128-char query cap and is kept when trimming."
            )
        ),
    ] = None,
    blocked_domains: Annotated[
        list[str] | None,
        Field(
            description=(
                "Exclude these domains (compiled into -site:). Counts toward the "
                "128-char query cap and is kept when trimming."
            )
        ),
    ] = None,
    lang: Annotated[
        str | None,
        Field(description='Language codes, e.g. "zh,en" (becomes lang:).'),
    ] = None,
    recency: Annotated[
        Recency | None,
        Field(description="Published within this window (becomes after:<date>)."),
    ] = None,
) -> SearchResponse:
    return await get_client().search(
        validate_query(query),
        max_num_results,
        need_content=need_content,
        original_question=original_question,
        localization=localization,
        allowed_domains=allowed_domains,
        blocked_domains=blocked_domains,
        lang=lang,
        recency=recency,
    )


@tool(
    title="Fetch a page as Markdown",
    description=(
        "Fetch one HTTP/HTTPS page through DeepSeek and return its title plus "
        "Markdown content, truncated to protect context. Fails when the URL is "
        "invalid, blocked by the site, has no extractable body, or targets a "
        "local/private address."
    ),
    annotations=READ_ONLY,
)
async def web_fetch_page(
    url: Annotated[
        str,
        Field(max_length=8192, description="Absolute HTTP/HTTPS URL, no credentials."),
    ],
    max_num_chars: Annotated[
        JsonInteger | None,
        Field(
            description=(
                "Return at most this many characters of Markdown. Values are "
                "clamped to 500-200000 and any clamp is reported. Omit for the "
                "server default (8000 chars)."
            )
        ),
    ] = None,
) -> FetchResponse:
    return await get_client().fetch(validate_url(url), max_num_chars=max_num_chars)


def run() -> None:
    """Serve web_search over stdio."""
    serve_stdio(server)


if __name__ == "__main__":
    run()
