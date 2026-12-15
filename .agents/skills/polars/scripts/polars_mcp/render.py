"""Markdown/JSON rendering and response-size clamping."""

import json
from collections.abc import Sequence
from typing import Any

import mistune
from mistune.inline_parser import InlineState
from mistune.renderers.markdown import MarkdownRenderer

from .errors import InvalidInputError
from .models import CLASS_NAMES, APIItem, APISummary, ItemType, NamespaceInfo, RelatedAPI, SearchHit

_AST_PARSER = mistune.create_markdown(renderer=None, plugins=["table", "strikethrough"])
_MARKDOWN_RENDERER = MarkdownRenderer()


def _inline_tokens(text: str) -> list[dict[str, Any]]:
    state = InlineState({"ref_links": {}})
    state.src = text
    return _AST_PARSER.inline.parse(state)


def _render_tokens(tokens: list[dict[str, Any]]) -> str:
    state = _AST_PARSER.block.state_cls()
    state.env = {"ref_links": {}}
    return str(_MARKDOWN_RENDERER(tokens, state)).rstrip("\n")


def _heading(text: str, level: int = 1) -> dict[str, Any]:
    return {
        "type": "heading",
        "children": _inline_tokens(text),
        "attrs": {"level": level},
        "style": "atx",
    }


def _paragraph(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "children": _inline_tokens(text)}


def _bullets(items: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "list",
        "children": [
            {
                "type": "list_item",
                "children": [{"type": "block_text", "children": _inline_tokens(item)}],
            }
            for item in items
        ],
        "tight": True,
        "bullet": "-",
        "attrs": {"depth": 0, "ordered": False},
    }


def clamp_text(text: str, max_num_chars: int) -> tuple[str, bool]:
    """Return ``text`` capped at ``max_num_chars`` and whether it was shortened."""
    if max_num_chars < 1:
        raise InvalidInputError(f"max_num_chars must be positive, got {max_num_chars}")
    if len(text) <= max_num_chars:
        return text, False
    notice = f"\n\n...[truncated: {len(text)} chars total, limit {max_num_chars}]"
    if max_num_chars <= len(notice):
        return text[:max_num_chars], True
    kept = text[: max_num_chars - len(notice)].rstrip()
    return kept + notice, True


def render_json(payload: object) -> str:
    """Render a structured payload as pretty JSON."""
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _signature_preview(signature: str, width: int) -> str:
    if not signature or signature == "(...)":
        return ""
    if len(signature) < width:
        return f"`{signature}`"
    return f"`{signature[: width - 3]}...`"


def _format_entry(label: str, signature: str, short_description: str, width: int) -> str:
    text = f"**{label}**{_signature_preview(signature, width)}"
    if short_description:
        text += f"\n{short_description}"
    return text


def _group_search_hits(hits: Sequence[SearchHit]) -> dict[str, list[SearchHit]]:
    groups: dict[str, list[SearchHit]] = {}
    for hit in hits:
        api = hit.api
        if api.item_type is ItemType.FUNCTION:
            group_name = "functions"
        elif api.owner_class == "Expr" and api.namespace is not None:
            group_name = f"Expr.{api.namespace}"
        elif api.owner_class in CLASS_NAMES:
            group_name = api.owner_class
        else:
            group_name = "other"
        groups.setdefault(group_name, []).append(hit)
    return groups


def _ordered_group_names(groups: dict[str, list[SearchHit]]) -> list[str]:
    preferred = ["functions", "DataFrame", "LazyFrame", "Series", "Expr"]
    ordered = [name for name in preferred if name in groups]
    ordered.extend(sorted(name for name in groups if name.startswith("Expr.")))
    ordered.extend(
        sorted(name for name in groups if name not in preferred and not name.startswith("Expr."))
    )
    return ordered


def render_search_markdown(query: str, hits: Sequence[SearchHit], total_matches: int) -> str:
    """Render grouped search hits as Markdown."""
    groups = _group_search_hits(hits)
    num_results = len(hits)
    if num_results == total_matches:
        summary = f"Found {total_matches} results:"
    else:
        summary = f"Found {total_matches} results ({num_results} shown):"
    tokens: list[dict[str, Any]] = [
        _heading(f"Search Results for '{query}'"),
        _paragraph(summary),
    ]
    for group_name in _ordered_group_names(groups):
        if group_name == "functions":
            heading = "Top-level Functions"
        elif group_name.startswith("Expr."):
            heading = f"{group_name} (Expression Namespace)"
        else:
            heading = f"{group_name} Methods"
        tokens.append(_heading(heading, level=2))
        tokens.append(
            _bullets(
                [
                    _format_entry(
                        hit.api.name,
                        hit.api.signature,
                        hit.api.short_description,
                        width=60,
                    )
                    for hit in groups[group_name]
                ]
            )
        )
    tokens.extend(
        [
            {"type": "thematic_break"},
            _paragraph("*Use `polars_get_docstring(name)` for full documentation.*"),
            _paragraph(
                "*Use `polars_browse_api(category)` to explore all methods in a class/namespace.*"
            ),
        ]
    )
    return _render_tokens(tokens)


def render_browse_class_markdown(
    category: str,
    items: Sequence[APISummary],
    total: int,
    namespaces: Sequence[NamespaceInfo],
) -> str:
    """Render browse results for one class or for top-level functions."""
    tokens: list[dict[str, Any]] = [
        _heading(f"{category} Methods"),
        _paragraph(f"Showing {len(items)} of {total} methods:"),
    ]
    if items:
        tokens.append(
            _bullets(
                [
                    _format_entry(
                        item.member_name,
                        item.signature,
                        item.short_description,
                        width=50,
                    )
                    for item in items
                ]
            )
        )
    if namespaces:
        tokens.append(_heading(f"Available Namespaces for {category}", level=2))
        tokens.append(
            _bullets(
                [
                    f"{info.name} ({info.num_methods} methods)"
                    for info in sorted(namespaces, key=lambda entry: entry.namespace)
                ]
            )
        )
    return _render_tokens(tokens)


def render_browse_namespace_markdown(
    class_name: str,
    namespace_name: str,
    items: Sequence[APISummary],
    total: int,
) -> str:
    """Render browse results for one class namespace."""
    tokens: list[dict[str, Any]] = [
        _heading(f"{class_name}.{namespace_name} Namespace"),
        _paragraph(f"Showing {len(items)} of {total} methods:"),
    ]
    if items:
        tokens.append(
            _bullets(
                [
                    _format_entry(
                        item.member_name,
                        item.signature,
                        item.short_description,
                        width=50,
                    )
                    for item in items
                ]
            )
        )
    return _render_tokens(tokens)


def render_namespaces_markdown(namespaces: Sequence[NamespaceInfo]) -> str:
    """Render every available namespace grouped by owning class."""
    tokens: list[dict[str, Any]] = [
        _heading("Available Namespaces"),
        _paragraph('Use `polars_browse_api("Class.namespace")` to explore methods.'),
    ]
    for class_name in CLASS_NAMES:
        class_namespaces = sorted(
            (info for info in namespaces if info.owner_class == class_name),
            key=lambda entry: entry.namespace,
        )
        if not class_namespaces:
            continue
        tokens.append(_heading(class_name, level=2))
        tokens.append(
            _bullets([f"**{info.name}** ({info.num_methods} methods)" for info in class_namespaces])
        )
    return _render_tokens(tokens)


def render_docstring_markdown(
    item: APIItem,
    docstring: str,
    related: Sequence[RelatedAPI],
) -> str:
    """Render one full API docstring with related methods."""
    tokens: list[dict[str, Any]] = [
        _heading(item.full_name),
        _paragraph(f"**Type:** {item.item_type.value}"),
    ]
    if item.owner_class is not None and item.owner_class != "":
        tokens.append(_paragraph(f"**Class:** {item.owner_class}"))
    if item.namespace is not None and item.namespace != "":
        tokens.append(_paragraph(f"**Namespace:** {item.namespace}"))
    if item.signature:
        tokens.append(_paragraph("**Signature:**"))
        tokens.append(
            {
                "type": "block_code",
                "raw": f"{item.name}{item.signature}",
                "style": "fenced",
                "marker": "```",
                "attrs": {"info": "python"},
            }
        )
    tokens.append(_heading("Documentation", level=2))
    parsed_doc = _AST_PARSER(docstring)
    if isinstance(parsed_doc, list):
        tokens.extend(parsed_doc)
    if related:
        tokens.append(_heading("Related Methods", level=2))
        tokens.append(
            _bullets(
                [
                    f"**{rel.name}**: {rel.short_description}"
                    if rel.short_description
                    else f"**{rel.name}**"
                    for rel in related
                ]
            )
        )
    return _render_tokens(tokens)


__all__ = [
    "clamp_text",
    "render_browse_class_markdown",
    "render_browse_namespace_markdown",
    "render_docstring_markdown",
    "render_json",
    "render_namespaces_markdown",
    "render_search_markdown",
]
