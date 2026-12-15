"""JSON serialization helpers for MCP responses.

Pydantic's schema serializers do not apply to ``pydantic_core.to_json`` when it
walks a stdlib dataclass directly, so :class:`SecID` fields are converted to
their canonical ``<market>.<code>`` strings before serialization.
"""

from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from enum import Enum
from pathlib import Path

from pydantic_core import to_json

from golden_duckie.core.types import SecID


def _to_json_serializable(value: object) -> object:
    if isinstance(value, SecID):
        return str(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: _to_json_serializable(getattr(value, field.name)) for field in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): _to_json_serializable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json_serializable(item) for item in value]
    return value


def serialize_payload(model: object) -> bytes:
    """Serialize an MCP response dataclass with SecIDs as wire strings."""
    return to_json(_to_json_serializable(model), fallback=str)


__all__ = ["serialize_payload"]
