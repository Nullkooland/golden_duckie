"""Search, browse and docstring queries over the indexed Polars API."""

from collections.abc import Sequence
from dataclasses import asdict

from .catalog_index import (
    _Catalog,
    _IndexedAPI,
    _load_catalog,
    warm_catalog,
)
from .errors import InvalidInputError, NotFoundError
from .models import (
    CLASS_NAMES,
    DEFAULT_MAX_OUTPUT_CHARS,
    MAX_NUM_BROWSE_RESULTS,
    MAX_NUM_SEARCH_RESULTS,
    APIItem,
    APISummary,
    BrowseResponse,
    DocstringResponse,
    NamespaceInfo,
    RelatedAPI,
    ResponseFormat,
    SearchHit,
    SearchResponse,
)
from .render import (
    clamp_text,
    render_browse_class_markdown,
    render_browse_namespace_markdown,
    render_docstring_markdown,
    render_json,
    render_namespaces_markdown,
    render_search_markdown,
)


def _normalize_api_name(name: str) -> str:
    """Normalize an API name by removing common prefixes."""
    normalized = name.strip()
    for prefix in ("polars.", "pl."):
        if normalized.startswith(prefix):
            return normalized.removeprefix(prefix)
    return normalized


def _parse_limit(limit: int, maximum: int) -> int:
    if not 1 <= limit <= maximum:
        raise InvalidInputError(f"limit must be between 1 and {maximum}, got {limit}")
    return limit


def _parse_query(query: str) -> str:
    normalized = query.strip()
    if not normalized:
        raise InvalidInputError("query must not be blank")
    return normalized


def _resolve_class_filter(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        raise InvalidInputError("class_filter must not be blank")
    for class_name in CLASS_NAMES:
        if class_name.lower() == stripped.lower():
            return class_name
    raise InvalidInputError(
        f"unknown class_filter {value!r}. Valid values: {', '.join(CLASS_NAMES)}"
    )


def _available_namespaces(catalog: _Catalog, class_names: Sequence[str]) -> list[str]:
    return sorted(
        {
            namespace
            for class_name in class_names
            for namespace in catalog.registry.get(class_name, {})
            if namespace != "_methods"
        }
    )


def _resolve_namespace_filter(
    catalog: _Catalog,
    value: str | None,
    class_filter: str | None,
) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        raise InvalidInputError("namespace_filter must not be blank")
    classes: Sequence[str] = (class_filter,) if class_filter is not None else CLASS_NAMES
    available = _available_namespaces(catalog, classes)
    normalized = stripped.lower()
    if normalized not in available:
        choices = ", ".join(available) if available else "none"
        raise InvalidInputError(
            f"unknown namespace_filter {value!r}. Available namespaces: {choices}"
        )
    return normalized


def _calculate_match_score(term: str, entry: _IndexedAPI) -> float:
    normalized = _normalize_api_name(term).lower()
    if not normalized:
        return 0.0
    name = entry.lower_name
    if normalized == name or name.endswith(f".{normalized}"):
        return 5.0
    if f".{normalized}." in name:
        return 3.0
    if normalized in name:
        score = 2.0
        if name.startswith(normalized):
            score += 0.5
        return score + len(normalized) / len(name)
    if normalized in entry.lower_short:
        return 1.5
    if normalized in entry.lower_doc:
        return 0.5
    return 0.0


def search_api(
    query: str,
    limit: int = 20,
    class_filter: str | None = None,
    namespace_filter: str | None = None,
    response_format: ResponseFormat = ResponseFormat.MARKDOWN,
    max_num_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
) -> SearchResponse:
    """Search the indexed Polars API and return grouped Markdown or JSON."""
    normalized_query = _parse_query(query)
    _parse_limit(limit, MAX_NUM_SEARCH_RESULTS)
    catalog = _load_catalog()
    resolved_class = _resolve_class_filter(class_filter)
    resolved_namespace = _resolve_namespace_filter(catalog, namespace_filter, resolved_class)
    terms = [term for term in normalized_query.replace(",", " ").lower().split() if term]

    scored: list[tuple[float, str]] = []
    if terms:
        for key, entry in catalog.entries.items():
            item = entry.item
            if resolved_class is not None and item.owner_class != resolved_class:
                continue
            if resolved_namespace is not None and item.namespace != resolved_namespace:
                continue
            total_score = sum(_calculate_match_score(term, entry) for term in terms)
            if total_score > 0:
                scored.append((round(total_score, 3), key))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    total_matches = len(scored)
    selected = scored[:limit]
    hits = [
        SearchHit(score=score, api=catalog.entries[key].item.to_summary())
        for score, key in selected
    ]

    if not hits:
        message = f"No results for '{normalized_query}'"
        if class_filter is not None or namespace_filter is not None:
            message += f" with filters (class={class_filter}, namespace={namespace_filter})"
        message += (
            "\n\nTry:\n- Broader search terms\n- Remove filters\n"
            "- Use `polars_browse_api` to explore available methods"
        )
        markdown, truncated = clamp_text(message, max_num_chars)
        return SearchResponse(
            query=normalized_query,
            num_results=0,
            num_total_matches=0,
            hits=[],
            truncated=truncated,
            markdown=markdown,
        )

    if response_format is ResponseFormat.JSON:
        payload = {
            "query": normalized_query,
            "count": len(hits),
            "total_matches": total_matches,
            "hits": [asdict(hit) for hit in hits],
        }
        rendered = render_json(payload)
    else:
        rendered = render_search_markdown(normalized_query, hits, total_matches)
    markdown, truncated = clamp_text(rendered, max_num_chars)
    return SearchResponse(
        query=normalized_query,
        num_results=len(hits),
        num_total_matches=total_matches,
        hits=hits,
        truncated=truncated,
        markdown=markdown,
    )


def _canonical_class(value: str) -> str | None:
    candidate = value.strip().lower()
    for class_name in CLASS_NAMES:
        if candidate == class_name.lower():
            return class_name
    return None


def _namespace_infos_for_class(catalog: _Catalog, class_name: str) -> list[NamespaceInfo]:
    sections = catalog.registry.get(class_name, {})
    return [
        NamespaceInfo(
            name=f"{class_name}.{namespace}",
            owner_class=class_name,
            namespace=namespace,
            num_methods=len(methods),
        )
        for namespace, methods in sorted(sections.items())
        if namespace != "_methods"
    ]


def _all_namespace_infos(catalog: _Catalog) -> list[NamespaceInfo]:
    infos: list[NamespaceInfo] = []
    for class_name in CLASS_NAMES:
        infos.extend(_namespace_infos_for_class(catalog, class_name))
    return infos


def _summaries(catalog: _Catalog, keys: Sequence[str]) -> list[APISummary]:
    return [catalog.entries[key].item.to_summary() for key in keys]


def _build_browse_response(
    *,
    category: str,
    total: int,
    items: list[APISummary],
    namespaces: list[NamespaceInfo],
    markdown: str,
    max_num_chars: int,
    num_results: int | None = None,
) -> BrowseResponse:
    rendered, truncated = clamp_text(markdown, max_num_chars)
    current_results = len(items) if num_results is None else num_results
    return BrowseResponse(
        category=category,
        num_total_items=total,
        num_results=current_results,
        has_more=current_results < total,
        items=items,
        namespaces=namespaces,
        truncated=truncated,
        markdown=rendered,
    )


def browse_api(
    category: str,
    limit: int = 50,
    max_num_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
) -> BrowseResponse:
    """Browse a class, namespace, top-level functions, or namespace list."""
    raw_category = category.strip()
    if not raw_category:
        raise InvalidInputError("category must not be blank")
    _parse_limit(limit, MAX_NUM_BROWSE_RESULTS)
    catalog = _load_catalog()

    if raw_category.lower() == "namespaces":
        namespaces = _all_namespace_infos(catalog)
        markdown = render_namespaces_markdown(namespaces)
        return _build_browse_response(
            category="namespaces",
            total=len(namespaces),
            items=[],
            namespaces=namespaces,
            markdown=markdown,
            max_num_chars=max_num_chars,
            num_results=len(namespaces),
        )

    parts = [part.strip() for part in raw_category.split(".")]
    if len(parts) == 1:
        token = parts[0]
        if token.lower() == "functions":
            methods = sorted(catalog.registry.get("functions", {}).get("_methods", ()))
            selected = methods[:limit]
            items = _summaries(catalog, selected)
            markdown = render_browse_class_markdown("functions", items, len(methods), [])
            return _build_browse_response(
                category="functions",
                total=len(methods),
                items=items,
                namespaces=[],
                markdown=markdown,
                max_num_chars=max_num_chars,
            )
        class_name = _canonical_class(token)
        if class_name is None:
            raise InvalidInputError(
                f"Unknown category: {category}\n\nValid options: DataFrame, LazyFrame, "
                "Expr, Series, functions, namespaces, or Class.namespace (e.g., Expr.str)"
            )
        methods = sorted(catalog.registry.get(class_name, {}).get("_methods", ()))
        selected = methods[:limit]
        items = _summaries(catalog, [f"{class_name}.{method}" for method in selected])
        namespaces = _namespace_infos_for_class(catalog, class_name)
        markdown = render_browse_class_markdown(class_name, items, len(methods), namespaces)
        return _build_browse_response(
            category=class_name,
            total=len(methods),
            items=items,
            namespaces=namespaces,
            markdown=markdown,
            max_num_chars=max_num_chars,
        )

    if len(parts) == 2:
        class_name = _canonical_class(parts[0])
        if class_name is None:
            raise InvalidInputError(
                f"Unknown class: {parts[0]!r}. Valid classes: {', '.join(CLASS_NAMES)}"
            )
        namespace_input = parts[1]
        sections = catalog.registry.get(class_name, {})
        available = sorted(name for name in sections if name != "_methods")
        namespace = next(
            (name for name in available if name.lower() == namespace_input.lower()),
            None,
        )
        if namespace is None:
            choices = ", ".join(available) if available else "none"
            raise InvalidInputError(
                f"Namespace '{namespace_input}' not found in {class_name}.\n\nAvailable: {choices}"
            )
        methods = sorted(sections[namespace])
        selected = methods[:limit]
        items = _summaries(
            catalog,
            [f"{class_name}.{namespace}.{method}" for method in selected],
        )
        markdown = render_browse_namespace_markdown(class_name, namespace, items, len(methods))
        return _build_browse_response(
            category=f"{class_name}.{namespace}",
            total=len(methods),
            items=items,
            namespaces=[],
            markdown=markdown,
            max_num_chars=max_num_chars,
        )

    raise InvalidInputError(
        f"Invalid category format: {category}\n\n"
        "Use: 'DataFrame', 'Expr.str', 'functions', or 'namespaces'"
    )


def _find_related_keys(catalog: _Catalog, item: APIItem) -> list[str]:
    candidates: list[str] = []
    for class_name in CLASS_NAMES:
        if class_name == item.owner_class:
            continue
        candidates.append(f"{class_name}.{item.member_name}")
        if item.namespace is not None:
            candidates.append(f"{class_name}.{item.namespace}.{item.member_name}")
    if item.namespace is not None and item.owner_class is not None:
        prefix = f"{item.owner_class}.{item.namespace}."
        siblings = [key for key in catalog.entries if key.startswith(prefix) and key != item.name]
        candidates.extend(siblings[:5])
    related: list[str] = []
    for candidate in candidates:
        if candidate != item.name and candidate in catalog.entries and candidate not in related:
            related.append(candidate)
    return related[:8]


def get_docstring(
    name: str,
    response_format: ResponseFormat = ResponseFormat.MARKDOWN,
    max_num_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
) -> DocstringResponse:
    """Return the full signature, docstring and related methods for one API name."""
    normalized = _normalize_api_name(name)
    if not normalized:
        raise InvalidInputError("name must not be blank")
    catalog = _load_catalog()
    key = normalized
    if key not in catalog.entries:
        lower = normalized.lower()
        matches = [candidate for candidate in catalog.entries if candidate.lower() == lower]
        if not matches:
            similar = [candidate for candidate in catalog.entries if lower in candidate.lower()][:5]
            message = f"'{name}' not found."
            if similar:
                message += f"\n\nDid you mean: {', '.join(similar)}"
            message += "\n\nUse `polars_search_api` to search, or `polars_browse_api` to explore."
            raise NotFoundError(message)
        key = matches[0]
    item = catalog.entries[key].item
    related_keys = _find_related_keys(catalog, item)
    related = [
        RelatedAPI(
            name=related_key,
            short_description=catalog.entries[related_key].item.short_description,
        )
        for related_key in related_keys
    ]
    docstring, doc_truncated = clamp_text(item.docstring, max_num_chars)

    if response_format is ResponseFormat.JSON:
        payload = {
            "name": item.name,
            "full_name": item.full_name,
            "item_type": item.item_type.value,
            "owner_class": item.owner_class,
            "namespace": item.namespace,
            "signature": item.signature,
            "short_description": item.short_description,
            "docstring": docstring,
            "related": [asdict(rel) for rel in related],
        }
        rendered = render_json(payload)
    else:
        rendered = render_docstring_markdown(item, docstring, related)
    markdown, md_truncated = clamp_text(rendered, max_num_chars)
    return DocstringResponse(
        name=item.name,
        full_name=item.full_name,
        item_type=item.item_type,
        owner_class=item.owner_class,
        namespace=item.namespace,
        signature=item.signature,
        short_description=item.short_description,
        docstring=docstring,
        related=related,
        truncated=doc_truncated or md_truncated,
        markdown=markdown,
    )


__all__ = [
    "browse_api",
    "get_docstring",
    "search_api",
    "warm_catalog",
]
