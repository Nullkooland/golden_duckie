"""Typed results for the Polars API reference tools.

Top-level MCP response dataclasses intentionally omit ``slots=True``: the
MCP SDK inspects class attributes when deriving output schemas and would
treat ``slots`` member descriptors as field defaults. Nested value objects
and internal dataclasses still use ``frozen=True, slots=True``.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

DEFAULT_MAX_OUTPUT_CHARS: Final = 25000
MAX_NUM_SEARCH_RESULTS: Final = 200
MAX_NUM_BROWSE_RESULTS: Final = 1000
CLASS_NAMES: Final[tuple[str, ...]] = ("DataFrame", "LazyFrame", "Expr", "Series")


class ItemType(StrEnum):
    """Kind of Polars API element indexed by the server."""

    CLASS = "class"
    METHOD = "method"
    NAMESPACE_METHOD = "namespace_method"
    FUNCTION = "function"


class ResponseFormat(StrEnum):
    """Text format of the tool response body."""

    MARKDOWN = "markdown"
    JSON = "json"


@dataclass(frozen=True, slots=True)
class APISummary:
    """Compact description of one API item, without its full docstring."""

    name: str
    member_name: str
    full_name: str
    item_type: ItemType
    owner_class: str | None
    namespace: str | None
    signature: str
    short_description: str


@dataclass(frozen=True, slots=True)
class APIItem:
    """Full indexed API item, including the complete docstring."""

    name: str
    member_name: str
    full_name: str
    item_type: ItemType
    owner_class: str | None
    namespace: str | None
    docstring: str
    signature: str
    short_description: str

    def to_summary(self) -> APISummary:
        """Return the compact representation used by search and browse."""
        return APISummary(
            name=self.name,
            member_name=self.member_name,
            full_name=self.full_name,
            item_type=self.item_type,
            owner_class=self.owner_class,
            namespace=self.namespace,
            signature=self.signature,
            short_description=self.short_description,
        )


@dataclass(frozen=True, slots=True)
class NamespaceInfo:
    """One accessor namespace exposed by a Polars class."""

    name: str
    owner_class: str
    namespace: str
    num_methods: int


@dataclass(frozen=True, slots=True)
class SearchHit:
    """A ranked search hit."""

    score: float
    api: APISummary


@dataclass(frozen=True)
class SearchResponse:
    """Answer of one ``polars_search_api`` call."""

    query: str
    num_results: int
    num_total_matches: int
    hits: list[SearchHit]
    truncated: bool
    markdown: str


@dataclass(frozen=True)
class BrowseResponse:
    """Answer of one ``polars_browse_api`` call."""

    category: str
    num_total_items: int
    num_results: int
    has_more: bool
    items: list[APISummary]
    namespaces: list[NamespaceInfo]
    truncated: bool
    markdown: str


@dataclass(frozen=True, slots=True)
class RelatedAPI:
    """A related API item listed next to a docstring."""

    name: str
    short_description: str


@dataclass(frozen=True)
class DocstringResponse:
    """Answer of one ``polars_get_docstring`` call."""

    name: str
    full_name: str
    item_type: ItemType
    owner_class: str | None
    namespace: str | None
    signature: str
    short_description: str
    docstring: str
    related: list[RelatedAPI]
    truncated: bool
    markdown: str


@dataclass(frozen=True)
class GuideResponse:
    """Answer of one ``polars_get_guide`` call."""

    guide: str
    filename: str
    chars: int
    truncated: bool
    markdown: str


__all__ = [
    "CLASS_NAMES",
    "DEFAULT_MAX_OUTPUT_CHARS",
    "MAX_NUM_BROWSE_RESULTS",
    "MAX_NUM_SEARCH_RESULTS",
    "APIItem",
    "APISummary",
    "BrowseResponse",
    "DocstringResponse",
    "GuideResponse",
    "ItemType",
    "NamespaceInfo",
    "RelatedAPI",
    "ResponseFormat",
    "SearchHit",
    "SearchResponse",
]
