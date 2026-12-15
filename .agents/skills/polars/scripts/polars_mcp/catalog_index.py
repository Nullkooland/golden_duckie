"""Introspect the installed Polars API and answer search/browse/doc queries."""

import inspect
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import Final

import polars as pl

from .models import (
    APIItem,
    ItemType,
)

_NO_DOCUMENTATION: Final = "No documentation available"
_MAIN_CLASSES: Final[tuple[tuple[str, object], ...]] = (
    ("DataFrame", pl.DataFrame),
    ("LazyFrame", pl.LazyFrame),
    ("Expr", pl.Expr),
    ("Series", pl.Series),
)
_MAIN_CLASS_NAMES: Final[frozenset[str]] = frozenset(name for name, _ in _MAIN_CLASSES)


@dataclass(frozen=True, slots=True)
class _IndexedAPI:
    item: APIItem
    lower_name: str
    lower_short: str
    lower_doc: str


@dataclass(frozen=True, slots=True)
class _Catalog:
    entries: Mapping[str, _IndexedAPI]
    registry: Mapping[str, Mapping[str, tuple[str, ...]]]


def _short_description(docstring: str | None) -> str:
    """Extract the first sentence/line as a short description."""
    if docstring is None or docstring == "":
        return ""
    first_line = docstring.split("\n", 1)[0].strip()
    if "." in first_line:
        return first_line.split(".", 1)[0] + "."
    if len(first_line) > 100:
        return first_line[:100] + "..."
    return first_line


def _describe_signature(member: object) -> str:
    if not callable(member):
        return "(...)"
    try:
        return str(inspect.signature(member))
    except ValueError, TypeError:
        return "(...)"


def _describe_member(container: object, member_name: str) -> tuple[str, str] | None:
    try:
        member = inspect.getattr_static(container, member_name)
    except AttributeError, TypeError:
        return None
    docstring = inspect.getdoc(member) or _NO_DOCUMENTATION
    return docstring, _describe_signature(member)


def _describe_callable(member: object) -> tuple[str, str]:
    docstring = inspect.getdoc(member) or _NO_DOCUMENTATION
    return docstring, _describe_signature(member)


def _indexed(item: APIItem) -> _IndexedAPI:
    return _IndexedAPI(
        item=item,
        lower_name=item.name.lower(),
        lower_short=item.short_description.lower(),
        lower_doc=item.docstring.lower(),
    )


def _make_item(
    *,
    name: str,
    member_name: str,
    item_type: ItemType,
    owner_class: str | None,
    namespace: str | None,
    docstring: str,
    signature: str,
) -> APIItem:
    return APIItem(
        name=name,
        member_name=member_name,
        full_name=f"polars.{name}",
        item_type=item_type,
        owner_class=owner_class,
        namespace=namespace,
        docstring=docstring,
        signature=signature,
        short_description=_short_description(docstring),
    )


def _create_test_instance(
    class_name: str,
) -> pl.DataFrame | pl.LazyFrame | pl.Expr | pl.Series | None:
    """Create a minimal test instance for namespace inspection."""
    match class_name:
        case "DataFrame":
            return pl.DataFrame({"_": [1]})
        case "LazyFrame":
            return pl.LazyFrame({"_": [1]})
        case "Expr":
            return pl.col("_")
        case "Series":
            return pl.Series("_", [1])
        case _:
            return None


def _class_accessor_names(cls: object) -> frozenset[str]:
    accessors = getattr(cls, "_accessors", ())
    if not isinstance(accessors, (set, frozenset, list, tuple)):
        return frozenset()
    return frozenset(name for name in accessors if isinstance(name, str))


def _index_namespace(
    *,
    class_name: str,
    namespace_name: str,
    test_instance: pl.DataFrame | pl.LazyFrame | pl.Expr | pl.Series,
    entries: dict[str, _IndexedAPI],
    registry: dict[str, dict[str, list[str]]],
) -> None:
    try:
        namespace_obj = getattr(test_instance, namespace_name)
    except ImportError, AttributeError, TypeError:
        return
    namespace_class = type(namespace_obj)
    registry[class_name][namespace_name] = []
    for ns_method_name in dir(namespace_class):
        if ns_method_name.startswith("_"):
            continue
        try:
            ns_member = getattr(namespace_class, ns_method_name)
        except AttributeError, TypeError:
            continue
        if not callable(ns_member):
            continue
        docstring, signature = _describe_callable(ns_member)
        registry[class_name][namespace_name].append(ns_method_name)
        key = f"{class_name}.{namespace_name}.{ns_method_name}"
        entries[key] = _indexed(
            _make_item(
                name=key,
                member_name=ns_method_name,
                item_type=ItemType.NAMESPACE_METHOD,
                owner_class=class_name,
                namespace=namespace_name,
                docstring=docstring,
                signature=signature,
            )
        )


def _build_catalog() -> _Catalog:
    entries: dict[str, _IndexedAPI] = {}
    registry_lists: dict[str, dict[str, list[str]]] = {}

    for class_name, cls in _MAIN_CLASSES:
        registry_lists[class_name] = {"_methods": []}
        class_doc = inspect.getdoc(cls) or _NO_DOCUMENTATION
        entries[class_name] = _indexed(
            _make_item(
                name=class_name,
                member_name=class_name,
                item_type=ItemType.CLASS,
                owner_class=class_name,
                namespace=None,
                docstring=class_doc,
                signature="",
            )
        )
        namespace_names = _class_accessor_names(cls)
        test_instance = _create_test_instance(class_name) if namespace_names else None
        for method_name in dir(cls):
            if method_name.startswith("_"):
                continue
            described = _describe_member(cls, method_name)
            if described is None:
                continue
            docstring, signature = described
            registry_lists[class_name]["_methods"].append(method_name)
            key = f"{class_name}.{method_name}"
            entries[key] = _indexed(
                _make_item(
                    name=key,
                    member_name=method_name,
                    item_type=ItemType.METHOD,
                    owner_class=class_name,
                    namespace=None,
                    docstring=docstring,
                    signature=signature,
                )
            )
            if method_name in namespace_names and test_instance is not None:
                _index_namespace(
                    class_name=class_name,
                    namespace_name=method_name,
                    test_instance=test_instance,
                    entries=entries,
                    registry=registry_lists,
                )

    registry_lists["functions"] = {"_methods": []}
    for name in dir(pl):
        if name.startswith("_") or name in _MAIN_CLASS_NAMES:
            continue
        obj = getattr(pl, name)
        if inspect.isclass(obj):
            docstring = inspect.getdoc(obj) or _NO_DOCUMENTATION
            entries[name] = _indexed(
                _make_item(
                    name=name,
                    member_name=name,
                    item_type=ItemType.CLASS,
                    owner_class=None,
                    namespace=None,
                    docstring=docstring,
                    signature="",
                )
            )
        elif callable(obj):
            docstring, signature = _describe_callable(obj)
            registry_lists["functions"]["_methods"].append(name)
            entries[name] = _indexed(
                _make_item(
                    name=name,
                    member_name=name,
                    item_type=ItemType.FUNCTION,
                    owner_class=None,
                    namespace=None,
                    docstring=docstring,
                    signature=signature,
                )
            )

    registry = {
        class_name: {namespace: tuple(methods) for namespace, methods in sections.items()}
        for class_name, sections in registry_lists.items()
    }
    return _Catalog(entries=entries, registry=registry)


@cache
def _load_catalog() -> _Catalog:
    return _build_catalog()


def warm_catalog() -> None:
    """Build the API catalog now instead of on the first tool call."""
    _load_catalog()


def _clear_catalog_cache() -> None:
    """Drop the cached API catalog (tests)."""
    _load_catalog.cache_clear()
