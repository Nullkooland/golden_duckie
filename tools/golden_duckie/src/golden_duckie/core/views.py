"""Compose wire-level response views from pure result models."""

from collections.abc import Callable
from dataclasses import fields, is_dataclass
from typing import cast


def build_view[SourceT, ViewT](view_type: type[ViewT], source: SourceT, *, markdown: str) -> ViewT:
    """Copy a pure result model's fields into a view and attach Markdown."""
    if not is_dataclass(source):
        raise TypeError(f"source must be a dataclass, got {type(source).__name__}")
    if not is_dataclass(view_type):
        raise TypeError(f"view_type must be a dataclass, got {view_type.__name__}")
    source_fields = {field.name for field in fields(source)}
    view_fields = {field.name for field in fields(view_type)}
    missing_in_view = source_fields - (view_fields - {"markdown"})
    extra_required = view_fields - source_fields - {"markdown"}
    if missing_in_view or extra_required:
        raise TypeError(
            f"{view_type.__name__} fields do not match {type(source).__name__}: "
            f"missing={sorted(missing_in_view)}, extra={sorted(extra_required)}"
        )
    values = {field.name: getattr(source, field.name) for field in fields(source)}
    values["markdown"] = markdown
    factory = cast(Callable[..., ViewT], view_type)
    return factory(**values)


__all__ = ["build_view"]
